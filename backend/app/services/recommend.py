"""Workload -> instance size, and right-sizing from measured usage.

The numbers are rules of thumb for picking a starting size; the right-sizing step
then corrects them from what the instance actually used."""

from __future__ import annotations

import math
from typing import Any

WORKLOADS: dict[str, dict[str, Any]] = {
    "notebook": {"label": "Jupyter 调试 / 课程作业", "params": []},
    "light": {"label": "轻量试用 / 学 Linux（不带 GPU）", "params": []},
    "web_service": {"label": "网站 / 后端 / 爬虫 / 机器人（不带 GPU）", "params": ["traffic"]},
    "cpu_batch": {"label": "数据预处理 / 编译 / 纯 CPU 计算", "params": ["threads"]},
    "data_science": {"label": "表格数据分析（pandas / sklearn / XGBoost）", "params": ["data_gb"]},
    "llm_infer": {"label": "大模型推理（自己用，单路）", "params": ["model_b", "quant", "ctx_k"]},
    "llm_serve": {"label": "大模型 API 服务（多人同时调用）", "params": ["model_b", "quant", "concurrency", "ctx_k"]},
    "llm_finetune": {"label": "大模型微调", "params": ["model_b", "method"]},
    "embed_rag": {"label": "Embedding / 向量检索 / 重排", "params": []},
    "train_small": {"label": "小模型训练（几千万到几亿参数）", "params": ["model_m"]},
    "cv_train": {"label": "视觉训练（ResNet / YOLO / ViT）", "params": []},
    "diffusion": {"label": "AI 出图（Stable Diffusion / Flux）", "params": ["sd_model"]},
    "speech": {"label": "语音识别 / 合成（Whisper / TTS）", "params": []},
    "rl_sim": {"label": "强化学习 / 仿真（多环境并行）", "params": ["envs"]},
    "cuda_dev": {"label": "CUDA / 算子开发和性能测试", "params": []},
    "multi_gpu": {"label": "多卡训练（DDP）", "params": []},
}

BYTES_PER_PARAM = {"fp16": 2.0, "int8": 1.05, "int4": 0.56}


DEFAULT_LIMITS = {"min_mem_mib": 1024, "min_sm_pct": 10, "ctx_mib": 384}
STEP_MIB = 256          # slice sizes are rounded up to this


def _card_info(node: dict) -> tuple[int, dict, str]:
    gpus = node.get("gpus", [])
    name = gpus[0]["name"] if gpus else ""
    card_mib = min(g["memory_mib"] for g in gpus) if gpus else 0
    limits = {**DEFAULT_LIMITS, **(node.get("gpu_limits") or {})}
    limits.setdefault("max_mem_mib", card_mib - limits["ctx_mib"])
    return card_mib, limits, name


def card_mib_of(node: dict | None) -> int:
    gpus = (node or {}).get("gpus") or []
    return min(g["memory_mib"] for g in gpus) if gpus else 16384


def slice_for(need_gb: float, card_mib: int, limits: dict) -> dict | None:
    """Smallest slice with `need_gb` of memory; None if it takes a whole card."""
    mem = int(math.ceil(need_gb * 1024 / STEP_MIB) * STEP_MIB)
    mem = max(mem, limits["min_mem_mib"])
    if mem > limits["max_mem_mib"] * 0.9:          # nearly a card: give the card
        return None
    return {"count": 1, "mem_mib": mem, "sm_pct": 0}


def gpu_label(g: dict, card_mib: int) -> str:
    if not g or g.get("count", 0) <= 0:
        return "不带 GPU"
    if g["count"] > 1 or not g.get("mem_mib"):
        return f"{g['count']} 张整卡"
    sm = g.get("sm_pct") or max(10, min(100, round(100 * (g["mem_mib"] + 384) / max(card_mib, 1))))
    return f"{g['mem_mib'] / 1024:.2f} GB 显存 + {sm}% 算力"


def _gpu_need_gb(workload: str, p: dict) -> tuple[float, list[str]]:
    why: list[str] = []
    if workload == "notebook":
        return 3.0, ["调试和小实验一般用不到几 GB 显存"]
    if workload == "llm_infer":
        b, q = float(p.get("model_b", 7)), p.get("quant", "fp16")
        ctx_k = max(1.0, float(p.get("ctx_k") or 8))
        w = b * BYTES_PER_PARAM.get(q, 2.0)
        # one stream, prompt prefilled in one piece (transformers, llama.cpp without -ub): besides the
        # KV cache the prefill activations grow with the prompt. Measured 3B fp16 on a V100:
        # 8K prompt +0.34 GB over the loaded weights, 30K +3.55 GB -> ~0.146 MB per token at 3B,
        # scaled like the KV cache (sqrt of size); the 20 % of the weights covers the first ~8K.
        long_ = ctx_k * 1024 * 0.24 * math.sqrt(max(b, 0.5) / 8) / 1024
        extra = max(0.0, long_ - 0.2 * w)
        need = w * 1.2 + 0.8 + extra
        why.append(f"{b:g}B 模型 {q} 权重约 {w:.1f} GB，加 20% KV cache / 激活和约 0.8 GB 运行时开销")
        if extra > 0:
            why.append(f"{ctx_k:g}K 上下文：KV cache 加整段预填充的激活约 {long_:.1f} GB，超出那 20% 的部分（{extra:.1f} GB）另加")
        why.append("实测 3B fp16 在 8 GB 切片里：8K 上下文峰值 7.2 GB，30K 上下文要 10.4 GB（放不下，所以上下文要按实际长度填）；"
                   "生成每秒约 18 个 token，整卡也只有 20 个，单路生成卡在 CPU 发 kernel 的速度上，不是切片限速")
        why.append("按一个人用、一次一路估算；要给多人同时调用，选「大模型 API 服务」，它按并发路数和上下文算 KV cache")
        return need, why
    if workload == "llm_serve":
        b, q = float(p.get("model_b", 7)), p.get("quant", "fp16")
        conc, ctx_k = max(1, int(float(p.get("concurrency") or 8))), max(1.0, float(p.get("ctx_k") or 8))
        w = b * BYTES_PER_PARAM.get(q, 2.0)
        # same base as llm_infer (weights x 1.2 + 0.8 GB: the 20 % covers one stream's KV and activations),
        # plus the KV cache beyond that 20 %, so 1 stream with a short context gives exactly llm_infer.
        # fp16 KV per token: ~0.13 MB at 8B with GQA (Llama-3-8B: 32 layers x 8 KV heads x 128 x 2 x 2 B),
        # growing slower than the parameter count
        kv = conc * ctx_k * 1024 * 0.13 * math.sqrt(max(b, 0.5) / 8) / 1024
        extra = max(0.0, kv - 0.2 * w)
        why.append(f"{b:g}B {q} 权重约 {w:.1f} GB，和「大模型推理」一样先加 20% 和 0.8 GB 运行时开销")
        why.append(f"{conc} 路并发 × {ctx_k:g}K 上下文的 KV cache 约 {kv:.1f} GB，超出那 20% 的部分（{extra:.1f} GB）另加")
        why.append("按分块预填充的服务引擎估算（llama-server、LMDeploy 都是）：实测 3B fp16、8 路 × 8K 在推荐的 12 GB 切片里峰值 11.3 GB，"
                   "生成合计每秒约 140 个 token；用 transformers 把 8 个长提示一次性一起预填充会显存不足")
        return w * 1.2 + 0.8 + extra, why
    if workload == "embed_rag":
        # measured bge-m3 fp16 on a V100: 32 / 64 / 128 x 512 tokens peaked at 3.6 / 4.6 / 6.7 GB,
        # 1 / 4 x 8192 at 3.0 / 4.6 GB; 37 docs of 512 tokens per second on a card, 13.5 on the 4 GB slice
        return 4.0, ["Embedding / 重排模型（bge-m3、bge-reranker 等）fp16 只有 1–3 GB，加批量推理的激活",
                     "实测 bge-m3：4 GB 放得下 batch 32 × 512 token（峰值 3.6 GB）或一次一段 8192 token（3.0 GB）；"
                     "batch 64 要 4.6 GB。编码速度跟算力份额走：4 GB 切片（约 27% 算力）每秒约 13 段 512 token，整卡约 37 段",
                     "这里只算检索部分；RAG 里生成回答的大模型按「大模型推理」或「大模型 API 服务」另算"]
    if workload == "diffusion":
        m = p.get("sd_model", "sdxl")
        why.append("这里按出图（推理）估算；训练 LoRA 显存约翻倍，SDXL 及以上要整卡")
        if m == "sd15":
            return 5.0, why + ["SD 1.5 出图约 4 GB 显存（512×512，fp16）"]
        if m == "sdxl":
            # measured on a V100 (diffusers): UNet + both text encoders load 7.1 GB; the default fp32 VAE decode
            # of a 1024 image peaked at 11.3 GB on a 12 GB slice (out of memory on 10 GB), 7.7 s per image;
            # VAE tiles of 512 bring it to 8.8 GB (8.2 s). The default tile is 1024, so enable_tiling() alone
            # does nothing at 1024.
            return 12.0, why + ["SDXL 1024×1024：UNet 和两个文本编码器 fp16 载入 7.1 GB；VAE 默认升到 fp32 解码，"
                                "实测峰值 11.3 GB，12 GB 切片每张约 7.7 秒（10 GB 在解码时显存不足）",
                                "VAE 分块默认就是 1024，对 1024 的图不起作用；把分块调小"
                                "（pipe.vae.enable_tiling(); pipe.vae.tile_sample_min_size = 512）峰值降到 8.8 GB，10 GB 切片就够，每张慢 0.5 秒"]
        return math.inf, why + ["Flux 的 fp16 权重放不进一张卡：用 fp8 / GGUF 量化，文本编码器放到 CPU（offload），给整卡"]
    if workload == "speech":
        # measured large-v3 fp16 on a V100, 30 s segments, 200 tokens each: 1 / 4 / 8 / 16 at a time
        # peaked at 3.7 / 4.6 / 5.7 / 8.0 GB and transcribed 3.8 / 14 / 27 / 54 s of audio per second
        return 6.0, ["Whisper large-v3 fp16 载入约 3.5 GB；6 GB 放得下一次 8 段 30 秒音频（实测峰值 5.7 GB），"
                     "每秒转写约 27 秒音频",
                     "批量越大越快：一次 1 段每秒只转写约 4 秒音频，16 段约 54 秒（要 8 GB）；单段速度卡在 CPU 上，切片和整卡一样快",
                     "TTS 模型大多更小"]
    if workload == "rl_sim":
        return 4.0, ["策略网络一般很小，显存给几 GB 就够；瓶颈在 CPU 上跑的环境"]
    if workload == "cuda_dev":
        return math.inf, ["测算子性能要独占整卡：和别人共用一张卡时，对方的负载会干扰计时"]
    if workload == "llm_finetune":
        b, m = float(p.get("model_b", 7)), p.get("method", "qlora")
        # per token of a step, gradient checkpointing on: the vocab logits of a 150K-vocab model in
        # fp16 + fp32 for the loss + their grads (~1.8 MB) plus the checkpointed layer inputs.
        # Measured Qwen2.5-3B LoRA r16 on a V100 (transformers + peft, fp16 autocast): weights 7.0 GB
        # loaded, 1 x 1024 -> 9.2 GB, 4 x 1024 and 1 x 4096 -> 15.0 GB; no checkpointing 1 x 1024 -> 13.8 GB.
        # QLoRA (bitsandbytes nf4): 2.5 GB loaded (embeddings stay fp16), 1 x 1024 -> 5.3 GB, 1 x 4096 -> 12.1 GB,
        # i.e. ~2.3 MB per token; 2.0 + 0.12 MB x B per token covers both.
        if m == "full":
            base = 16 * b
            why.append(f"全参数微调（fp16 混合精度 + Adam）每参数约 16 字节：{b:g}B ≈ {base:.0f} GB")
        elif m == "lora":
            base = 2 * b
            why.append(f"LoRA：fp16 权重 {base:.1f} GB 冻结，适配器和它的优化器只占几十 MB")
        else:
            base = 0.56 * b
            why.append(f"QLoRA：4-bit 权重约 {base:.1f} GB（词嵌入层仍是 fp16），适配器和它的优化器只占几十 MB")
        fixed = 1.6 if m == "qlora" else 1.3      # CUDA context, allocator slack; QLoRA also its fp16 embeddings
        for tokens in (2048, 1024):                # a shorter step before a second card
            act = tokens * (2.0 + 0.12 * b) / 1024
            if base + act + fixed <= 15:
                break
        why.append(f"激活按每步 {tokens} 个 token（batch 1 × {tokens}）、开梯度检查点（gradient_checkpointing=True）算，约 {act:.1f} GB；"
                   "大词表（Qwen 15 万）的 logits 和它的梯度每个 token 就要约 1.8 MB")
        why.append("实测 Qwen2.5-3B：LoRA batch 1 × 1024 开检查点峰值 9.2 GB（整卡每秒约 1800 token），不开检查点 13.8 GB；"
                   "QLoRA 1 × 1024 开检查点 5.3 GB（每秒约 1400 token），1 × 4096 要 12.1 GB")
        return base + act + fixed, why

    if workload == "train_small":
        m = float(p.get("model_m", 100))
        # per token of the batch: the vocab logits in fp16 + fp32 for the loss + their grads (~0.6 MB at a
        # 50K vocab) plus layer activations growing with the model. Measured GPT-2 124M on a V100
        # (transformers, fp16 autocast + AdamW): batch 2/4/8 x 1024 peaked at 5.5/8.6/14.5 GB,
        # i.e. 2 GB of model states + ~1.5 MB per token.
        for tokens in (4096, 2048, 1024):          # a smaller batch before a second card
            act = tokens * (0.6 + 0.0073 * m) / 1024
            need = 0.016 * m + act + 0.8
            if need <= 15:
                break
        why.append(f"{m:g}M 参数 × 每参数约 16 字节（权重 + 梯度 + Adam）≈ {0.016*m:.1f} GB")
        why.append(f"激活按每步 {tokens} 个 token（batch {tokens // 1024} × 1024）算，约 {act:.1f} GB："
                   "词表 logits 和它的梯度每个 token 就要约 0.6 MB")
        why.append("实测 GPT-2 124M（fp16 混合精度 + AdamW）：batch 2 / 4 / 8 × 1024 的显存峰值 5.5 / 8.6 / 14.5 GB，"
                   "整卡每秒约 3 万 token。显存不够就减 batch、用梯度累积")
        return need, why
    if workload in ("cv_train", "multi_gpu"):
        return math.inf, ["视觉训练的 batch 越大越快，给整卡"]
    return 0.0, []


def recommend(workload: str, params: dict, node: dict, gpu_name_hint: str = "") -> dict:
    if workload not in WORKLOADS:
        raise ValueError(f"不认识的负载类型：{workload}")
    card_mib, limits, gpu_name = _card_info(node)
    card_gb = card_mib / 1024
    gpu_name = gpu_name or gpu_name_hint
    n_cards = len(node.get("gpus", []))
    reasons: list[str] = []
    warnings: list[str] = []
    gpu: dict = {"count": 0, "mem_mib": 0, "sm_pct": 0}

    disk = 50
    if workload == "light":
        cpus, mem, disk = 0.25, 0.5, 10
        reasons.append("最小规格：0.25 个 CPU、0.5 GB 内存，够开终端、装软件、写代码；闲着时几乎不花钱")
        reasons.append("要在 Jupyter 里跑带 GPU 的作业，选「Jupyter 调试 / 课程作业」（带 3 GB 显存）")
        reasons.append("实测速度约为 2 线程实例的 1/4：pip 装 requests + rich 约 70 秒，Python 启动一次约 0.4 秒；"
                       "装软件时内存会顶到 0.5 GB（多是文件缓存），能装完。要同时开几个常驻程序就把内存加到 1 GB")
        reasons.append("跑起来嫌慢可以随时改规格；内存不够时还能临时借（见置顶公告）")
    elif workload == "web_service":
        t = params.get("traffic", "low")
        cpus, mem = {"low": (0.5, 1), "mid": (2, 4), "high": (4, 8)}.get(t, (0.5, 1))
        disk = 20
        reasons.append({"low": "个人网站、小 API、定时爬虫、聊天机器人（每秒一两百个请求以内）：0.5 个 CPU、1 GB 内存足够",
                        "mid": "每秒几百个请求、带数据库：2 线程、4 GB",
                        "high": "每秒上千个请求，或者要同时跑好几个服务：4 线程、8 GB"}.get(t, ""))
        reasons.append("实测：最简单的处理（查一次 SQLite、返回 20 条 JSON）每个 CPU 每秒约 1100 个请求（0.5 个 CPU 约 570 个）；"
                       "用 Django / Flask 这类框架、渲染模板时，每个请求要多花几倍 CPU，上面的档位已按这个余量划分")
        reasons.append("对外访问用实例页里映射的端口；不带 GPU")
    elif workload == "cpu_batch":
        threads = int(params.get("threads") or 16)
        cpus, mem = threads, max(16, 2 * threads)
        reasons.append(f"{threads} 线程，每线程配 2 GB 内存；不带 GPU，按量只算 CPU 和内存")
    elif workload == "data_science":
        d = max(0.1, float(params.get("data_gb") or 2))
        cpus = 4 if d < 5 else 8
        mem = max(2 * cpus, int(math.ceil((3 * d + 2) / 4) * 4))     # at least 2 GB per thread, as CPU batch work
        disk = max(20, int(math.ceil((3 * d + 10) / 10) * 10))
        reasons.append(f"pandas 读进内存后通常是文件大小的 2–3 倍，处理时还要复制：{d:g} GB 数据配 {mem} GB 内存"
                       "（实测 1.8 GB CSV 在 4 线程 8 GB 的实例里：进程峰值 5.0 GB，读入 4.7 秒，排序 6.2 秒）")
        reasons.append(f"{cpus} 线程：XGBoost / LightGBM / sklearn 的 n_jobs 能用满；不带 GPU")
        reasons.append("这里按数据量配内存；如果是按线程数开的大批量处理（分词、转格式、编译），选「数据预处理 / 编译 / 纯 CPU 计算」")
        if d > 30:
            warnings.append("数据比较大：用 polars / DuckDB 或分块读取（chunksize），比整个读进 pandas 省很多内存")
    else:
        need, why = _gpu_need_gb(workload, params)
        reasons += why
        whole = {"count": 1, "mem_mib": 0, "sm_pct": 0}
        if workload == "multi_gpu":
            gpu = {"count": max(2, n_cards), "mem_mib": 0, "sm_pct": 0}
            reasons.append(f"DDP 用 {gpu['count']} 张整卡")
        elif need == math.inf or not card_mib:
            gpu = whole
        else:
            fit = slice_for(need, card_mib, limits) if need <= card_gb else None
            if fit:
                gpu = fit
                reasons.append(f"需要约 {need:.1f} GB 显存 → 切 {fit['mem_mib']/1024:.2f} GB，"
                               f"算力按显存比例给（约 {gpu_label(fit, card_mib).split('+ ')[1]}）")
            elif need <= card_gb:
                gpu = whole
                reasons.append(f"需要约 {need:.1f} GB 显存，接近一整张卡（{card_gb:.0f} GB）→ 整卡")
            else:
                cards = math.ceil(need / max(card_gb, 1e-6))
                if cards > n_cards:
                    warnings.append(f"约需 {need:.0f} GB 显存，超过这台机器全部 {n_cards} 张卡（每张 {card_gb:.0f} GB）。"
                                    "换更小的模型，或用更低精度（int4 / QLoRA）")
                    cards = n_cards
                gpu = {"count": max(cards, 1), "mem_mib": 0, "sm_pct": 0}
                reasons.append(f"需要约 {need:.0f} GB 显存 → {gpu['count']} 张整卡")
                if workload == "llm_infer" and params.get("quant", "fp16") == "fp16":
                    b = float(params.get("model_b", 7))
                    for q in ("int8", "int4"):
                        if b * BYTES_PER_PARAM[q] * 1.2 + 0.8 <= card_gb:
                            reasons.append(f"换成 {q} 量化可以放进一张卡，价格减半以上")
                            break
        from app.services.pricing import gpu_cards
        card_equiv = gpu_cards({"gpu": gpu}, card_mib or 16384)
        per_card_cpu = 10 if workload == "cv_train" else 6
        cpus = max(4, math.ceil(per_card_cpu * card_equiv / 2) * 2)
        if workload == "cv_train":
            reasons.append("数据增强 / 解码吃 CPU：每张卡配约 10 个线程给 DataLoader。实测 10 线程的实例约供应 1100 张/秒"
                           "（224 随机裁剪 + 翻转，num_workers=9）；ResNet-18 这类小模型 GPU 吃得更快，可以把线程加上去")
        if workload == "rl_sim":
            envs = max(1, int(float(params.get("envs") or 16)))
            cpus = max(4, int(math.ceil(envs / 2) * 2))
            reasons.append(f"{envs} 个环境并行，每个环境一个线程（SubprocVecEnv / Isaac 之外的 CPU 仿真）")
        if workload == "cuda_dev":
            cpus = 8
            reasons.append("8 线程：编译 CUDA / C++ 扩展时 make -j 能快不少")
        gpu_gb = card_equiv * card_gb
        if workload in ("llm_infer", "llm_serve", "llm_finetune"):
            b = float(params.get("model_b", 7))
            # QLoRA quantizes on load from fp16 checkpoints; inference loads the stored precision
            bpp = BYTES_PER_PARAM.get(params.get("quant", "fp16"), 2.0) if workload != "llm_finetune" else 2.0
            mem = max(16, math.ceil(bpp * b * 1.2 + 8))
            reasons.append(f"加载约 {bpp*b:.0f} GB 的权重需要同样大小的内存中转")
        elif workload == "diffusion" and params.get("sd_model") == "flux":
            mem = 48
            reasons.append("Flux 的文本编码器（T5，约 9 GB）放在内存里跑，内存给 48 GB")
        elif workload == "rl_sim":
            mem = max(16, 2 * cpus)            # 2 GB per thread, as for CPU batch work
        else:
            mem = max(16, math.ceil(gpu_gb * 2))
        mem = int(math.ceil(mem / 4) * 4)
        if "V100" in gpu_name or "Volta" in gpu_name:
            if workload in ("llm_infer", "llm_serve", "embed_rag", "diffusion", "speech"):
                warnings.append("V100 不支持 bf16：模型用 fp16 加载（torch_dtype=torch.float16），bf16 的权重也按 fp16 跑")
            else:
                warnings.append("V100 不支持 bf16：训练用 fp16 混合精度（torch.autocast(dtype=torch.float16) + GradScaler）")
            warnings.append("FlashAttention-2 需要 Ampere 及以上：transformers 里用 attn_implementation=\"sdpa\"")
            if workload == "llm_infer":
                warnings.append("推理引擎先试 transformers 或 llama.cpp，它们支持 V100")
            if workload == "llm_serve":
                warnings.append("新版 vLLM 不支持 V100：多路并发服务用 llama.cpp 的 llama-server（-np 设并发数）"
                                "或 LMDeploy（TurboMind 引擎支持 V100）")

    if workload in ("llm_infer", "llm_serve", "llm_finetune"):
        b = float(params.get("model_b", 7))
        wgb = b * (BYTES_PER_PARAM.get(params.get("quant", "fp16"), 2.0) if workload != "llm_finetune" else 2.0)
        disk = max(50, int(math.ceil((wgb * 2 + 20) / 10) * 10))
        reasons.append(f"数据盘 {disk} GB：放权重（约 {wgb:.0f} GB）" + ("和检查点" if workload == "llm_finetune" else "，换模型时新旧两份都放得下"))
    elif workload == "diffusion":
        disk = 100
        reasons.append("数据盘 100 GB：底模、LoRA 和出图结果")

    def num(x: float) -> int | float:
        return int(x) if float(x).is_integer() else float(x)
    spec = {"cpus": num(cpus), "mem_gb": num(mem), "gpu": gpu, "disk_gb": disk}
    return {"workload": workload, "label": WORKLOADS[workload]["label"], "spec": spec,
            "reasons": reasons, "warnings": warnings, **fits_now(spec, node)}


def fits_now(spec: dict, node: dict) -> dict:
    cap = node.get("capacity", {})
    blockers = []
    free_cpu = cap.get("cpus_total", 0) - cap.get("cpus_used", 0)
    if spec["cpus"] >= 1:
        # elastic CPU: whole cores of long-idle instances also take a new instance
        free_cpu += cap.get("cpus_idle_lendable", 0)
    if spec["cpus"] < 1:
        # fractional: room on a shared core, or a new whole core (2 threads)
        if spec["cpus"] > cap.get("shared_room", 0) and free_cpu < 2:
            blockers.append("CPU 现在没有空的物理核，也没有共享核还放得下")
    elif spec["cpus"] > free_cpu:
        blockers.append(f"CPU 线程现在只剩 {free_cpu}")
    free_mem = cap.get("mem_total_gb", 0) - cap.get("mem_used_gb", 0)
    if spec["mem_gb"] > free_mem:
        blockers.append(f"内存现在只剩 {free_mem} GB")
    g = spec.get("gpu") or {}
    cards = node.get("gpus", [])
    if g.get("count", 0) > 0:
        if g["count"] > 1 or not (g.get("mem_mib") or g.get("share")):
            empty = sum(1 for c in cards if c.get("whole_card_free"))
            if empty < g["count"]:
                blockers.append(f"空着的整卡现在有 {empty} 张，需要 {g['count']} 张；可以先用无卡模式开机")
        else:
            card_mib = card_mib_of(node)
            mem = g.get("mem_mib") or (card_mib - 4 * 384) * int(g["share"]) // 4   # older n/4 form
            sm = g.get("sm_pct") or max(10, min(100, round(100 * (mem + 384) / card_mib)))
            if not any(c.get("free_mem_mib", 0) >= mem and c.get("free_sm_pct", 0) >= sm for c in cards):
                best = max(cards, key=lambda c: c.get("free_mem_mib", 0), default=None)
                left = f"（剩得最多的卡还有 {best['free_mem_mib']/1024:.1f} GB / {best['free_sm_pct']}%）" if best else ""
                blockers.append(f"没有哪张卡还放得下 {mem/1024:.2f} GB + {sm}% 算力{left}；可以改小，或先用无卡模式开机")
    return {"fits_now": not blockers, "blockers": blockers}


def rightsize(spec: dict, usage: dict | None, node: dict) -> list[dict]:
    """Suggestions from at least ~15 min of samples on the current size."""
    if not usage or usage.get("window_s", 0) < 900:
        return []
    out: list[dict] = []
    cpus = float(spec["cpus"])
    cpus = int(cpus) if cpus.is_integer() else cpus   # fractional: 0.25 / 0.5 / 0.75
    cpu_p95 = usage["cpu_pct"]["p95"] / 100          # busy threads
    floor = 4 if (spec.get("gpu") or {}).get("count", 0) > 0 else 2
    if cpus > floor and cpu_p95 < 0.3 * cpus:
        new = max(floor, int(math.ceil(cpu_p95 * 1.5 / 2) * 2))
        if new < cpus:
            out.append({"field": "cpus", "from": cpus, "to": new,
                        "why": f"CPU 95 分位只用到约 {cpu_p95:.1f} 个线程"})
    if usage["cpu_pct"]["p95"] > 90 * cpus:
        to = 1 if cpus < 1 else cpus * 2
        out.append({"field": "cpus", "from": cpus, "to": to, "why": "CPU 一直跑满，DataLoader 可能在拖 GPU"})
    mem, peak = float(spec["mem_gb"]), usage["mem_gb"]["peak"]
    mem = int(mem) if mem.is_integer() else mem
    if peak > 0.9 * mem:
        to = mem * 2 if mem < 4 else int(math.ceil(mem * 1.5 / 4) * 4)
        out.append({"field": "mem_gb", "from": mem, "to": int(to) if float(to).is_integer() else to,
                    "why": f"内存峰值 {peak:.1f} GB，接近上限，容易被 OOM 杀掉"})
    elif mem > 16 and peak < 0.4 * mem:
        new = max(8, int(math.ceil(peak * 1.6 / 4) * 4))
        if new < mem:
            out.append({"field": "mem_gb", "from": mem, "to": new, "why": f"内存峰值只有 {peak:.1f} GB"})
    g = spec.get("gpu") or {}
    if g.get("count", 0) == 1:
        gpeak = usage["gpu_mem_mib"]["peak"]
        sm_avg = usage["gpu_sm_pct"]["avg"]
        card_mib, limits, _ = _card_info(node)
        card_mib = card_mib or 16384
        cur = g.get("mem_mib") or (card_mib - limits["ctx_mib"])
        if gpeak < 100 and sm_avg < 1:
            out.append({"field": "gpu", "from": g, "to": {"count": 0, "mem_mib": 0, "sm_pct": 0},
                        "why": "这段时间 GPU 没被用过，可以用无卡模式开机，只付 CPU 和内存"})
        else:
            fit = slice_for(gpeak * 1.3 / 1024, card_mib, limits)
            if fit and fit["mem_mib"] <= cur - 1024:
                out.append({"field": "gpu", "from": g, "to": fit,
                            "why": f"显存峰值 {gpeak/1024:.1f} GB，{fit['mem_mib']/1024:.2f} GB 的切片就够"})
            elif g.get("mem_mib") and gpeak > 0.9 * g["mem_mib"]:
                bigger = slice_for(g["mem_mib"] * 1.5 / 1024, card_mib, limits) or {"count": 1, "mem_mib": 0, "sm_pct": 0}
                out.append({"field": "gpu", "from": g, "to": bigger,
                            "why": f"显存峰值 {gpeak/1024:.1f} GB，贴着上限，随时会显存不足"})
    return out

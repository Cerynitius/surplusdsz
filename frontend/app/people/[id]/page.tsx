"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useAuth } from "@/components/auth-provider";
import { ContactBlock } from "@/components/contact-block";
import { MachineTable } from "@/components/machine-card";
import { api } from "@/lib/api";
import { btnGhost } from "@/lib/cn";
import type { Person } from "@/lib/types";

export default function PersonPage() {
  const params = useParams<{ id: string }>();
  const { user } = useAuth();
  const [person, setPerson] = useState<Person | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Person>(`/api/v1/people/${params.id}`)
      .then(setPerson)
      .catch((err) => setError(err.message));
  }, [params.id]);

  if (error) return <p className="text-danger">{error}</p>;
  if (!person) return <p className="text-muted">加载中</p>;

  const isSelf = user?.id === person.id;

  return (
    <div className="space-y-8">
      <header className="flex items-start justify-between gap-4">
        <h1 className="text-xl font-semibold">{person.display_name}</h1>
        {isSelf ? (
          <Link href="/me" className={btnGhost}>
            编辑
          </Link>
        ) : null}
      </header>

      <section className="border border-line bg-surface p-5">
        {person.bio ? <p className="mb-4">{person.bio}</p> : null}
        <h2 className="mb-2 text-sm text-muted">联系方式</h2>
        <ContactBlock person={person} empty="暂无" />
      </section>

      <section>
        <h2 className="mb-3 text-base font-medium">机器</h2>
        <MachineTable machines={person.machines} />
      </section>
    </div>
  );
}

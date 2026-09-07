import { hasContacts, type Contacts } from "@/lib/types";

const FIELDS: Array<{ key: keyof Contacts; label: string }> = [
  { key: "contact_email", label: "邮箱" },
  { key: "wechat", label: "微信" },
  { key: "wechat_group_nick", label: "群昵称" },
  { key: "contact_other", label: "其他" },
];

export function ContactBlock({
  person,
  empty = null,
}: {
  person: Contacts | null | undefined;
  empty?: string | null;
}) {
  if (!hasContacts(person)) {
    return empty ? <p className="text-sm text-muted">{empty}</p> : null;
  }

  return (
    <dl className="grid gap-1 text-sm sm:grid-cols-2">
      {FIELDS.map((field) => {
        const value = person?.[field.key];
        if (!value || field.key === "bio") return null;
        return (
          <div key={field.key} className="flex gap-2">
            <dt className="shrink-0 text-muted">{field.label}</dt>
            <dd className="min-w-0 break-all">{value}</dd>
          </div>
        );
      })}
    </dl>
  );
}

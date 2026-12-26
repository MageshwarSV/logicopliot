/** A person's designation: a short list, and "Other" to type anything else (what was typed before stays). */
import { useState } from "react";
import { Input, Select } from "../../components/ui/Input";

const ROLES = ["Owner", "Managing Director", "Director", "Operations Head", "IT Head", "Accounts"];

export function RoleSelect({ value, onChange }: { value: string; onChange: (role: string) => void }) {
  const [other, setOther] = useState(!!value && !ROLES.includes(value));
  return (
    <div className="grid content-start gap-2">
      <Select label="Designation" value={other ? "other" : value}
        onChange={(e) => { const o = e.target.value === "other"; setOther(o); onChange(o ? "" : e.target.value); }}>
        <option value="">Choose</option>
        {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
        <option value="other">Other</option>
      </Select>
      {other && <Input label="Type the designation" value={value} maxLength={100} onChange={(e) => onChange(e.target.value)} />}
    </div>
  );
}

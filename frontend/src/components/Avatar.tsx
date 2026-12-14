import { useState } from "react";
import type { ReactNode } from "react";
import { UserRound } from "lucide-react";
import { avatarSource } from "../lib/profile";

export function Avatar({ name, image, fallback }: { name: string; image?: string | null; fallback?: ReactNode }) {
  const [failed, setFailed] = useState<string>();
  const initials = name.trim().split(/[\s._@-]+/u, 2).map((part) => Array.from(part)[0]).join("").toUpperCase();
  return (
    <span className="account-avatar" aria-hidden="true">
      {image && image !== failed
        ? <img src={avatarSource(image)} alt="" onError={() => setFailed(image)} />
        : fallback ?? (initials || <UserRound size={18} />)}
    </span>
  );
}

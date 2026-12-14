import { useState } from "react";
import type { ChangeEvent, FormEvent } from "react";
import { Camera, LockKeyhole, UserRound } from "lucide-react";
import { authApi } from "../api/services";
import type { ProfilePatch, User } from "../api/types";
import { useAuth, updateSignedIn } from "../auth/Auth";
import { Avatar } from "../components/Avatar";
import { ErrorBox, PageTitle } from "../components/UI";
import { AVATAR_TYPES, credentialsPatchSchema, encodeAvatar, profilePatchSchema } from "../lib/profile";

function ProfileDetails({ user }: { user: User }) {
  const [name, setName] = useState<string>();
  const [avatar, setAvatar] = useState<string | null>();
  const [preparing, setPreparing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [saved, setSaved] = useState(false);
  const currentName = name ?? user.display_name ?? "";
  const currentAvatar = avatar === undefined ? user.avatar_jpeg_base64 : avatar;
  const photoAction = currentAvatar ? "Заменить фото" : "Выбрать фото";
  const changes: ProfilePatch = {};
  if ((currentName.trim() || null) !== (user.display_name ?? null)) changes.display_name = currentName.trim() || null;
  if ((currentAvatar ?? null) !== (user.avatar_jpeg_base64 ?? null)) changes.avatar_jpeg_base64 = currentAvatar ?? null;
  const edited = Object.keys(changes).length > 0;

  async function choosePhoto(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setError(null);
    setSaved(false);
    setPreparing(true);
    try {
      setAvatar(await encodeAvatar(file));
    } catch (issue) {
      setError(issue);
    } finally {
      setPreparing(false);
    }
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!edited || saving || preparing) return;
    setSaved(false);
    const parsed = profilePatchSchema.safeParse(changes);
    if (!parsed.success) {
      setError(new Error(parsed.error.issues[0].message));
      return;
    }
    setError(null);
    setSaving(true);
    try {
      await updateSignedIn(await authApi.updateProfile(parsed.data));
      setName(undefined);
      setAvatar(undefined);
      setSaved(true);
    } catch (issue) {
      setError(issue);
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="profile-card" onSubmit={(event) => void save(event)} noValidate>
      <h2><UserRound size={20} aria-hidden="true" /> Личные данные</h2>
      <fieldset disabled={saving}>
        <div className="profile-photo">
          <label className={currentAvatar ? "profile-photo-picker has-photo" : "profile-photo-picker"}
            title={photoAction}>
            <Avatar name={currentName || user.email} image={currentAvatar} fallback={<Camera size={24} />} />
            {currentAvatar && (
              <span className="profile-photo-edit" aria-hidden="true"><Camera size={14} /></span>
            )}
            <input type="file" aria-label={photoAction} accept={AVATAR_TYPES.join(",")}
              disabled={preparing} onChange={(event) => void choosePhoto(event)} />
          </label>
          {currentAvatar && (
            <button className="text-button profile-remove-photo" type="button" disabled={preparing}
              onClick={() => { setAvatar(null); setError(null); setSaved(false); }}>
              Удалить фото
            </button>
          )}
          {preparing && <span className="muted small" role="status">Подготовка фото…</span>}
        </div>
        <label className="profile-field">
          Ник
          <input value={currentName} maxLength={40} autoComplete="nickname"
            placeholder="Например, Саша" onChange={(event) => { setName(event.target.value); setSaved(false); }} />
        </label>
        {!!error && <ErrorBox error={error} />}
        {saved && <p className="profile-notice" role="status">Профиль сохранён.</p>}
        <button className="button primary" disabled={!edited || preparing}>
          {saving ? "Сохраняем…" : "Сохранить профиль"}
        </button>
      </fieldset>
    </form>
  );
}

function AccountCredentials({ email }: { email: string }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving) return;
    const data = new FormData(event.currentTarget);
    const emailInput = String(data.get("email") ?? "").trim().toLowerCase();
    const password = String(data.get("new_password") ?? "");
    const confirmation = String(data.get("confirmation") ?? "");
    if (password !== confirmation) {
      setError(new Error("Новые пароли не совпадают."));
      return;
    }
    const parsed = credentialsPatchSchema.safeParse({
      current_password: data.get("current_password"),
      ...(emailInput && emailInput !== email.toLowerCase() ? { email: emailInput } : {}),
      ...(password ? { new_password: password } : {}),
    });
    if (!parsed.success) {
      setError(new Error(parsed.error.issues[0].message));
      return;
    }
    setError(null);
    setSaving(true);
    try {
      await authApi.updateCredentials(parsed.data);
      window.location.replace("/login?credentials=updated");
    } catch (issue) {
      setError(issue);
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="profile-card" onSubmit={(event) => void save(event)} noValidate>
      <h2><LockKeyhole size={20} aria-hidden="true" /> Данные для входа</h2>
      <p className="profile-email"><span>Текущий email</span><strong>{email}</strong></p>
      <fieldset disabled={saving}>
        <label className="profile-field">
          Новый email
          <input name="email" type="email" autoComplete="email" maxLength={254} />
        </label>
        <div className="profile-password-fields">
          <label className="profile-field">
            Новый пароль
            <input name="new_password" type="password" autoComplete="new-password" maxLength={128} />
          </label>
          <label className="profile-field">
            Повторите новый пароль
            <input name="confirmation" type="password" autoComplete="new-password" maxLength={128} />
          </label>
        </div>
        <label className="profile-field">
          Текущий пароль
          <input name="current_password" type="password" autoComplete="current-password" maxLength={128} />
        </label>
        <p className="muted small">После смены email или пароля потребуется войти снова.</p>
        {!!error && <ErrorBox error={error} />}
        <button className="button secondary">{saving ? "Обновляем…" : "Обновить данные для входа"}</button>
      </fieldset>
    </form>
  );
}

export function ProfilePage() {
  const { user } = useAuth();
  if (!user) return null;
  return (
    <section className="profile-page" key={user.user_id}>
      <PageTitle title="Мой профиль" />
      <div className="profile-grid">
        <ProfileDetails user={user} />
        <AccountCredentials email={user.email} />
      </div>
    </section>
  );
}

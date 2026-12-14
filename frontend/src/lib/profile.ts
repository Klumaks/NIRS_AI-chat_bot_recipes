import { z } from "zod";
import { emailSchema, passwordSchema } from "./forms";

export const MAX_AVATAR_BYTES = 128 * 1024;
export const AVATAR_SIZE = 256;
export const MAX_AVATAR_FILE_BYTES = 10 * 1024 * 1024;
export const AVATAR_TYPES = ["image/jpeg", "image/png", "image/webp"];
export const avatarSource = (base64: string) => "data:image/jpeg;base64," + base64;

function isAvatar(value: string) {
  try {
    const bytes = atob(value);
    return bytes.length <= MAX_AVATAR_BYTES && btoa(bytes) === value &&
      bytes.startsWith("\xff\xd8\xff") && bytes.endsWith("\xff\xd9");
  } catch {
    return false;
  }
}

export const displayNameSchema = z.string().trim().min(1, "Введите ник или очистите поле.")
  .max(40, "Ник должен содержать не более 40 символов.")
  .regex(/^[^\x00-\x1f\x7f]+$/u, "Ник должен быть в одну строку.");

export const profilePatchSchema = z.object({
  display_name: displayNameSchema.nullable().optional(),
  avatar_jpeg_base64: z.string().max(Math.ceil(MAX_AVATAR_BYTES / 3) * 4)
    .refine(isAvatar, "Передайте JPEG размером до 128 КиБ.").nullable().optional(),
}).strict().refine((value) => Object.keys(value).length > 0, "Укажите изменения профиля.");

export const credentialsPatchSchema = z.object({
  current_password: z.string().min(1, "Введите текущий пароль.").max(128, "Не более 128 символов"),
  email: emailSchema.transform((email) => email.toLowerCase()).optional(),
  new_password: passwordSchema.optional(),
}).strict().refine((value) => value.email !== undefined || value.new_password !== undefined,
  "Укажите новый email или пароль.");

export async function encodeAvatar(file: File) {
  if (!AVATAR_TYPES.includes(file.type) || file.size > MAX_AVATAR_FILE_BYTES)
    throw new Error("Выберите JPEG, PNG или WebP размером до 10 МБ.");

  const bitmap = await createImageBitmap(file).catch(() => {
    throw new Error("Не удалось открыть изображение.");
  });
  try {
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = AVATAR_SIZE;
    const context = canvas.getContext("2d");
    if (!context) throw new Error("Не удалось подготовить изображение.");
    const size = Math.min(bitmap.width, bitmap.height);
    context.fillStyle = "#fffdfa";
    context.fillRect(0, 0, AVATAR_SIZE, AVATAR_SIZE);
    context.drawImage(bitmap, (bitmap.width - size) / 2, (bitmap.height - size) / 2,
      size, size, 0, 0, AVATAR_SIZE, AVATAR_SIZE);
    const image = canvas.toDataURL("image/jpeg", 0.82).split(",")[1];
    if (!image || !isAvatar(image)) throw new Error("Не удалось подготовить JPEG до 128 КиБ.");
    return image;
  } finally {
    bitmap.close();
  }
}

const DEVICE_KEY = "oas.deviceId";
const USER_KEY = "oas.userId";

/** A random id for this browser, so the server can tell when a session moves device. */
export function deviceId(): string {
  let id = localStorage.getItem(DEVICE_KEY);
  if (!id) {
    id = crypto.randomUUID();
    localStorage.setItem(DEVICE_KEY, id);
  }
  return id;
}

/** The signed-in user's id, remembered so an exam can resume after an offline reload. */
export function rememberUser(userId: string | null): void {
  if (userId) localStorage.setItem(USER_KEY, userId);
  else localStorage.removeItem(USER_KEY);
}

export function rememberedUser(): string | null {
  return localStorage.getItem(USER_KEY);
}

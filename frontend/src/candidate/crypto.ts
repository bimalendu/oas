/** Opening the encrypted paper bundle: AES-256-GCM, blob = nonce(12) || ciphertext || tag. */

import type { Bundle } from "../shared/types";

const NONCE_BYTES = 12;
const BUNDLE_CACHE = "oas-bundles-v1";

function base64ToBytes(b64: string): Uint8Array<ArrayBuffer> {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

function uuidBytes(uuid: string): Uint8Array<ArrayBuffer> {
  const hex = uuid.replace(/-/g, "");
  const bytes = new Uint8Array(16);
  for (let i = 0; i < 16; i++) bytes[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  return bytes;
}

function hex(buffer: ArrayBuffer): string {
  return [...new Uint8Array(buffer)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Import the key from POST /sessions/start. It can decrypt but can never be read back. */
export function importBundleKey(b64: string): Promise<CryptoKey> {
  return crypto.subtle.importKey("raw", base64ToBytes(b64), "AES-GCM", false, ["decrypt"]);
}

/**
 * Fetch the encrypted bundle, from Cache Storage when it is there (it is immutable and
 * content-addressed), checking its SHA-256 so a damaged copy is never used.
 */
export async function loadBundleBytes(url: string, sha256: string): Promise<ArrayBuffer> {
  const cache = "caches" in globalThis ? await caches.open(BUNDLE_CACHE) : null;
  const cached = await cache?.match(url);
  if (cached) {
    const bytes = await cached.arrayBuffer();
    if (hex(await crypto.subtle.digest("SHA-256", bytes)) === sha256) return bytes;
    await cache?.delete(url);
  }
  const response = await fetch(url, { credentials: "omit" });
  if (!response.ok) throw new Error(`Bundle download failed (${String(response.status)})`);
  const bytes = await response.arrayBuffer();
  if (hex(await crypto.subtle.digest("SHA-256", bytes)) !== sha256) {
    throw new Error("Bundle checksum mismatch");
  }
  await cache?.put(
    url,
    new Response(bytes, { headers: { "Content-Type": "application/octet-stream" } }),
  );
  return bytes;
}

/** Download a bundle ahead of the exam so a dropped connection at the start doesn't matter. */
export async function prefetchBundle(url: string, sha256: string): Promise<void> {
  await loadBundleBytes(url, sha256);
}

export async function decryptBundle(
  bytes: ArrayBuffer,
  key: CryptoKey,
  paperSetId: string,
): Promise<Bundle> {
  const aad = new Uint8Array([
    ...new TextEncoder().encode("oas-bundle:"),
    ...uuidBytes(paperSetId),
  ]);
  const plaintext = await crypto.subtle.decrypt(
    { name: "AES-GCM", iv: bytes.slice(0, NONCE_BYTES), additionalData: aad },
    key,
    bytes.slice(NONCE_BYTES),
  );
  return JSON.parse(new TextDecoder().decode(plaintext)) as Bundle;
}

import { readFileSync } from "node:fs";

export const STAFF_FILE = ".auth/staff.json";

export interface StaffCredentials {
  tenant: string;
  email: string;
  password: string;
  /** Unique per run, to keep generated names apart. */
  run: string;
}

export function staffCredentials(): StaffCredentials {
  return JSON.parse(readFileSync(STAFF_FILE, "utf8")) as StaffCredentials;
}

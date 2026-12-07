import { useQuery } from "@tanstack/react-query";

import { rememberUser } from "../candidate/device";
import { apiFetch, IDENTITY_API } from "./api";
import { useAuthStore } from "./authStore";
import type { Me, RoleCode } from "./types";

export async function fetchMe(): Promise<Me> {
  const me = await apiFetch<Me>(`${IDENTITY_API}/me`);
  rememberUser(me.id);
  return me;
}

export function useMe() {
  const token = useAuthStore((s) => s.accessToken);
  return useQuery({
    queryKey: ["me"],
    queryFn: fetchMe,
    enabled: token !== null,
    staleTime: 60_000,
  });
}

export function hasRole(me: Me | undefined, ...roles: RoleCode[]): boolean {
  return !!me && me.roles.some((r) => roles.includes(r));
}

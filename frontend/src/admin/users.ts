import { useQuery } from "@tanstack/react-query";

import { apiFetch, IDENTITY_API, query } from "../shared/api";
import type { RoleCode, User, UserList } from "../shared/types";

const PAGE = 500;

/** Every user with a role, page by page (a pilot has hundreds, not millions). */
export async function allUsers(role?: RoleCode): Promise<User[]> {
  const out: User[] = [];
  for (let offset = 0; ; offset += PAGE) {
    const page = await apiFetch<UserList>(
      `${IDENTITY_API}/users${query({ role, limit: PAGE, offset })}`,
    );
    out.push(...page.items);
    if (page.items.length < PAGE) return out;
  }
}

export function useUsers(role?: RoleCode) {
  return useQuery({ queryKey: ["users", role ?? "all"], queryFn: () => allUsers(role) });
}

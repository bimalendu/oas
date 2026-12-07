import type { CandidateRow } from "../shared/types";

/** RFC 4180 CSV: quoted fields, doubled quotes, commas and newlines inside quotes. */
export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [];
  let field = "";
  let quoted = false;
  const src = text.replace(/^\uFEFF/, ""); // Excel's byte-order mark
  for (let i = 0; i < src.length; i++) {
    const c = src.charAt(i);
    if (quoted) {
      if (c === '"' && src.charAt(i + 1) === '"') {
        field += '"';
        i++;
      } else if (c === '"') quoted = false;
      else field += c;
    } else if (c === '"') quoted = true;
    else if (c === ",") {
      row.push(field);
      field = "";
    } else if (c === "\n" || c === "\r") {
      if (c === "\r" && src.charAt(i + 1) === "\n") i++;
      row.push(field);
      rows.push(row);
      row = [];
      field = "";
    } else field += c;
  }
  if (field !== "" || row.length > 0) {
    row.push(field);
    rows.push(row);
  }
  return rows.filter((r) => r.some((cell) => cell.trim() !== ""));
}

const HEADERS: Record<keyof CandidateRow, string[]> = {
  roll_number: ["roll_number", "roll number", "roll no", "roll_no", "rollno", "roll"],
  full_name: ["full_name", "full name", "name", "candidate name"],
  email: ["email", "e-mail", "email address"],
};

const ROLL = /^[A-Z0-9][A-Z0-9/_.-]{0,31}$/;

export interface ParsedCandidates {
  rows: CandidateRow[];
  /** Line numbers (1-based, as in a spreadsheet) with what's wrong. */
  problems: { line: number; problem: "roll" | "name" | "email" | "duplicate" | "header" }[];
}

export function parseCandidates(text: string): ParsedCandidates {
  const table = parseCsv(text);
  const problems: ParsedCandidates["problems"] = [];
  const header = (table[0] ?? []).map((h) => h.trim().toLowerCase());
  const col = (k: keyof CandidateRow) => header.findIndex((h) => HEADERS[k].includes(h));
  const iRoll = col("roll_number");
  const iName = col("full_name");
  const iEmail = col("email");
  if (iRoll < 0 || iName < 0) return { rows: [], problems: [{ line: 1, problem: "header" }] };

  const rows: CandidateRow[] = [];
  const seen = new Set<string>();
  table.slice(1).forEach((cells, i) => {
    const line = i + 2;
    const roll = (cells[iRoll] ?? "").trim().toUpperCase();
    const name = (cells[iName] ?? "").trim();
    const email = iEmail >= 0 ? (cells[iEmail] ?? "").trim().toLowerCase() : "";
    if (!ROLL.test(roll)) problems.push({ line, problem: "roll" });
    else if (!name || name.length > 200) problems.push({ line, problem: "name" });
    else if (email && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email))
      problems.push({ line, problem: "email" });
    else if (seen.has(roll)) problems.push({ line, problem: "duplicate" });
    else {
      seen.add(roll);
      rows.push(
        email
          ? { roll_number: roll, full_name: name, email }
          : { roll_number: roll, full_name: name },
      );
    }
  });
  return { rows, problems };
}

function cell(value: string): string {
  return /[",\n\r]/.test(value) ? `"${value.replace(/"/g, '""')}"` : value;
}

export function toCsv(rows: string[][]): string {
  return rows.map((r) => r.map(cell).join(",")).join("\r\n") + "\r\n";
}

export function download(filename: string, text: string): void {
  const url = URL.createObjectURL(new Blob(["\uFEFF", text], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 1000);
}

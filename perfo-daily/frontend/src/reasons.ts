// Powody odrzucenia zadania. Pytanie pomocnicze ma wydobyć konkret, z którego da się poprawić regułę.
export type Reason = { key: string; label: string; short: string; effect: string; ask: string };
export const REASONS: Reason[] = [
  { key: "intended", label: "To celowe, tak ma być", short: "celowe", effect: "Zadanie nie wróci przez 30 dni.", ask: "Skąd taka decyzja? (np. test, wymóg marki)" },
  { key: "already_done", label: "Już to zrobione albo rozwiązane inaczej", short: "już zrobione", effect: "Zadanie nie wróci przez 14 dni.", ask: "Co zostało zrobione?" },
  { key: "not_worth", label: "Za mały efekt, nie warto", short: "nie warto", effect: "Zadanie nie wróci przez 30 dni.", ask: "Od jakiej kwoty lub skali byłoby warto?" },
  { key: "blocked", label: "Nie mogę: brak uprawnień, budżetu lub decyzji", short: "zablokowane", effect: "Zadanie wróci po 7 dniach.", ask: "Czego lub kogo potrzebujesz?" },
  { key: "bad_advice", label: "Problem jest, ale zalecenie jest złe", short: "złe zalecenie", effect: "Obniża trafność reguły. Zadanie nie wróci przez 30 dni.", ask: "Co należałoby zrobić zamiast tego?" },
  { key: "bad_rule", label: "Reguła się myli, tu nie ma problemu", short: "reguła się myli", effect: "Obniża trafność reguły. Zadanie nie wróci przez 30 dni.", ask: "Czego reguła nie uwzględnia?" },
  { key: "bad_data", label: "Dane są błędne", short: "złe dane", effect: "Obniża trafność reguły. Zadanie wróci po 7 dniach.", ask: "Która liczba się nie zgadza i jaka jest poprawna?" },
  { key: "other", label: "Inny powód", short: "inne", effect: "Zadanie nie wróci przez 30 dni.", ask: "Napisz krótko, dlaczego" },
];
export const reasonLabel = (k?: string | null) => REASONS.find((r) => r.key === k)?.label ?? "bez powodu";
export const reasonShort = (k?: string | null) => REASONS.find((r) => r.key === k)?.short ?? (k || "bez powodu");

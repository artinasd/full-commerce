/** Iranian digit normalization, phone, postal code, and address formatting utilities. */

const FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹";
const AR_DIGITS = "٠١٢٣٤٥٦٧٨٩";

export function toLatinDigits(value: string): string {
  return value.replace(/[۰-۹٠-٩]/g, (ch) => {
    const fa = FA_DIGITS.indexOf(ch);
    if (fa >= 0) return String(fa);
    const ar = AR_DIGITS.indexOf(ch);
    return ar >= 0 ? String(ar) : ch;
  });
}

export function normalizeIranPhoneInput(raw: string): string {
  let cleaned = toLatinDigits(raw).replace(/[\s\-().]+/g, "");
  if (cleaned.startsWith("+98")) cleaned = "0" + cleaned.slice(3);
  else if (cleaned.startsWith("0098")) cleaned = "0" + cleaned.slice(4);
  else if (cleaned.startsWith("98") && cleaned.length === 12) cleaned = "0" + cleaned.slice(2);
  else if (cleaned.startsWith("9") && cleaned.length === 10) cleaned = "0" + cleaned;
  return cleaned;
}

export function normalizeIranPostalInput(raw: string): string {
  return toLatinDigits(raw).replace(/[\s\-_]+/g, "");
}

export function isValidIranPostalFormat(raw: string, allowPoBox = false): boolean {
  const cleaned = normalizeIranPostalInput(raw);
  const pattern = allowPoBox ? /^(?!(\d)\1{3})[13-9]{5}\d{5}$/ : /^(?!(\d)\1{3})[13-9]{4}[1346-9]\d{5}$/;
  return pattern.test(cleaned);
}

export function normalizePersianSearch(value: string): string {
  return toLatinDigits(value)
    .replaceAll("ي", "ی")
    .replaceAll("ى", "ی")
    .replaceAll("ك", "ک")
    .replaceAll("ة", "ه")
    .replaceAll("أ", "ا")
    .replaceAll("إ", "ا")
    .replaceAll("آ", "ا")
    .replaceAll("ؤ", "و")
    .replaceAll("\u200c", " ")
    .replace(/\s+/g, " ")
    .trim()
    .toLowerCase();
}

export function formatIranAddress(addr: Record<string, string | null | undefined>): string {
  const parts: string[] = [];
  if (addr.region) parts.push(`استان ${addr.region}`);
  if (addr.city) parts.push(`شهر ${addr.city}`);
  if (addr.street) parts.push(addr.street);
  if (addr.building_number) parts.push(`پلاک ${addr.building_number}`);
  if (addr.floor) parts.push(`طبقه ${addr.floor}`);
  if (addr.unit) parts.push(`واحد ${addr.unit}`);
  if (addr.postal) parts.push(`کد پستی ${addr.postal}`);
  return parts.join("، ");
}

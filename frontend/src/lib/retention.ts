export type Tier = { label: string; minimum_irr: number; multiplier_bps: number };

export type RetentionRules = {
  points_enabled: boolean;
  spend_step_irr: number;
  points_per_step: number;
  expiry_days: number;
  credit_irr_per_point: number;
  gift_vouchers: boolean;
  referral_points: number;
  tiers: Tier[];
  recovery_hours: number;
  reengagement_days: number;
  reengagement_tag: string;
};

export type RetentionSummary = {
  available_points: number | string;
  debt_points: number | string;
  points_enabled: boolean;
  next_expiry: string | null;
  qualifying_spend_irr: number | string;
  tier: Tier | null;
  next_tier: Tier | null;
  credit_irr_per_point: number;
  gift_vouchers: boolean;
  referral_code: string | null;
  referral_count: number | null;
  referral_joined: boolean;
  marketing_email: boolean;
  marketing_sms: boolean;
  sms_available: boolean;
  email_verified: boolean;
  phone_verified: boolean;
  entries: { id: string; kind: string; points: number; amount_irr: number; created_at: string }[];
};

export type RecoveryItems = {
  items: { plan_id: string; quantity: number; name: string; slug: string; single: boolean }[];
  unavailable: number;
};

export const retentionPath = "/account/retention";
export const asPersianNumber = (value: string | number | bigint) => BigInt(value).toLocaleString("fa-IR");

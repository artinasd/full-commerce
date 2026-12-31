"use client";

import { useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";
import { normalizePersianSearch } from "@/lib/iran";

export type IranCity = { slug: string; name_fa: string; name_en: string };
export type IranProvince = {
  code: string;
  slug: string;
  name_fa: string;
  name_en: string;
  capital: string;
  postal_prefixes: string[];
  cities: IranCity[];
};

let cachedProvinces: IranProvince[] | null = null;
let loadingPromise: Promise<IranProvince[]> | null = null;

function loadIranProvinces(): Promise<IranProvince[]> {
  if (cachedProvinces) return Promise.resolve(cachedProvinces);
  if (!loadingPromise) {
    loadingPromise = apiFetch<{ provinces: IranProvince[] }>("/locations/iran")
      .then((res) => {
        cachedProvinces = res.provinces || [];
        return cachedProvinces;
      })
      .catch(() => {
        loadingPromise = null;
        return [];
      });
  }
  return loadingPromise;
}

export function IranLocationPicker({
  province,
  city,
  onProvinceChange,
  onCityChange,
  provinceLabel = "استان",
  cityLabel = "شهر",
  disabled = false,
}: {
  province: string;
  city: string;
  onProvinceChange: (value: string) => void;
  onCityChange: (value: string) => void;
  provinceLabel?: string;
  cityLabel?: string;
  disabled?: boolean;
}) {
  const [provinces, setProvinces] = useState<IranProvince[]>(cachedProvinces || []);
  const [provOpen, setProvOpen] = useState(false);
  const [cityOpen, setCityOpen] = useState(false);

  useEffect(() => {
    if (cachedProvinces) return;
    let active = true;
    void loadIranProvinces().then((list) => {
      if (active) setProvinces(list);
    });
    return () => {
      active = false;
    };
  }, []);

  const selectedProvince = useMemo(() => {
    const key = normalizePersianSearch(province);
    if (!key) return null;
    return (
      provinces.find(
        (p) =>
          normalizePersianSearch(p.name_fa) === key ||
          normalizePersianSearch(p.code) === key ||
          normalizePersianSearch(p.slug) === key,
      ) || null
    );
  }, [provinces, province]);

  const filteredProvinces = useMemo(() => {
    const key = normalizePersianSearch(province);
    if (!key) return provinces;
    const matches = provinces.filter(
      (p) =>
        normalizePersianSearch(p.name_fa).includes(key) ||
        normalizePersianSearch(p.name_en).includes(key),
    );
    return matches.length ? matches : provinces;
  }, [provinces, province]);

  const filteredCities = useMemo(() => {
    const pool = selectedProvince ? selectedProvince.cities : [];
    const key = normalizePersianSearch(city);
    if (!key) return pool;
    const matches = pool.filter(
      (c) =>
        normalizePersianSearch(c.name_fa).includes(key) ||
        normalizePersianSearch(c.name_en).includes(key),
    );
    return matches.length ? matches : pool;
  }, [selectedProvince, city]);

  return (
    <>
      <label className="relative">
        {provinceLabel}
        <input
          name="region"
          role="combobox"
          aria-expanded={provOpen}
          aria-autocomplete="list"
          required
          minLength={2}
          maxLength={80}
          disabled={disabled}
          autoComplete="shipping address-level1"
          placeholder="جستجو یا انتخاب استان"
          value={province}
          onFocus={() => setProvOpen(true)}
          onBlur={() => setTimeout(() => setProvOpen(false), 150)}
          onChange={(e) => {
            onProvinceChange(e.target.value);
            setProvOpen(true);
          }}
        />
        {provOpen && filteredProvinces.length > 0 && (
          <ul
            role="listbox"
            className="absolute z-30 mt-1 max-h-52 w-full overflow-auto rounded-lg border border-black/15 bg-white p-1 text-sm text-slate-900 shadow-lg dark:border-white/15 dark:bg-slate-900 dark:text-slate-100"
          >
            {filteredProvinces.slice(0, 31).map((p) => (
              <li
                key={p.code}
                role="option"
                aria-selected={selectedProvince?.code === p.code}
                className="cursor-pointer rounded px-2.5 py-1.5 hover:bg-black/5 dark:hover:bg-white/10"
                onMouseDown={(e) => {
                  e.preventDefault();
                  onProvinceChange(p.name_fa);
                  if (selectedProvince?.code !== p.code) {
                    onCityChange(p.capital);
                  }
                  setProvOpen(false);
                }}
              >
                {p.name_fa}
              </li>
            ))}
          </ul>
        )}
      </label>

      <label className="relative">
        {cityLabel}
        <input
          name="city"
          role="combobox"
          aria-expanded={cityOpen}
          aria-autocomplete="list"
          required
          minLength={2}
          maxLength={80}
          disabled={disabled}
          autoComplete="shipping address-level2"
          placeholder={selectedProvince ? `جستجوی شهر در ${selectedProvince.name_fa}` : "ابتدا استان را انتخاب کنید"}
          value={city}
          onFocus={() => setCityOpen(true)}
          onBlur={() => setTimeout(() => setCityOpen(false), 150)}
          onChange={(e) => {
            onCityChange(e.target.value);
            setCityOpen(true);
          }}
        />
        {cityOpen && filteredCities.length > 0 && (
          <ul
            role="listbox"
            className="absolute z-30 mt-1 max-h-52 w-full overflow-auto rounded-lg border border-black/15 bg-white p-1 text-sm text-slate-900 shadow-lg dark:border-white/15 dark:bg-slate-900 dark:text-slate-100"
          >
            {filteredCities.slice(0, 30).map((c) => (
              <li
                key={c.slug}
                role="option"
                aria-selected={normalizePersianSearch(city) === normalizePersianSearch(c.name_fa)}
                className="cursor-pointer rounded px-2.5 py-1.5 hover:bg-black/5 dark:hover:bg-white/10"
                onMouseDown={(e) => {
                  e.preventDefault();
                  onCityChange(c.name_fa);
                  setCityOpen(false);
                }}
              >
                {c.name_fa}
              </li>
            ))}
          </ul>
        )}
      </label>
    </>
  );
}

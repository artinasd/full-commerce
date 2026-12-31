"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";
import { useState, type ReactNode } from "react";
import { number } from "@/lib/store";

export function ContentSlider({ slides, label }: { slides: ReactNode[]; label: string }) {
  const [index, setIndex] = useState(0);
  return <div className="sf-slider" role="group" aria-label={label || "اسلایدر تصویر"}>
    <div aria-live="polite">{slides[index]}</div>
    {slides.length > 1 && <div className="sf-slider-controls">
      <button type="button" onClick={() => setIndex((index + slides.length - 1) % slides.length)} aria-label="تصویر قبلی">
        <ChevronRight size={18} aria-hidden/>
      </button>
      <span>{number(index + 1)} از {number(slides.length)}</span>
      <button type="button" onClick={() => setIndex((index + 1) % slides.length)} aria-label="تصویر بعدی">
        <ChevronLeft size={18} aria-hidden/>
      </button>
    </div>}
  </div>;
}

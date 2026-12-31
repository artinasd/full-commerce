"use client";

import { ChevronLeft, ChevronRight, Inbox, X } from "lucide-react";
import { useEffect, useId, useRef, type ReactNode } from "react";

export function Field({label, children}: {label:ReactNode;children:ReactNode}) {
  return <label className="m-field">{label}{children}</label>;
}

export function Empty({children}: {children:ReactNode}) {
  return <div className="m-empty" role="status"><Inbox size={26} aria-hidden />{children}</div>;
}

export function Pager({page, more, onChange}: {page:number;more:boolean;onChange:(page:number)=>void}) {
  return <nav className="m-row m-pager" aria-label="صفحه‌بندی">
    <button type="button" disabled={page<=1} onClick={()=>onChange(page-1)}><ChevronRight size={16}/> قبلی</button>
    <span>صفحه {page.toLocaleString("fa-IR")}</span>
    <button type="button" disabled={!more} onClick={()=>onChange(page+1)}>بعدی <ChevronLeft size={16}/></button>
  </nav>;
}

export function Dialog({title, onClose, children}: {title:ReactNode;onClose:()=>void;children:ReactNode}) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(()=>{
    const dialog=ref.current!;
    dialog.showModal();
    return ()=>dialog.close();
  },[]);
  return <dialog className="m-dialog" ref={ref} aria-labelledby={id}
    onKeyDown={e=>{if(e.key==="Escape"&&!e.nativeEvent.isComposing){e.preventDefault();e.stopPropagation();onClose()}}}
    onCancel={e=>{e.preventDefault();onClose()}}>
    <div className="m-between"><h2 id={id}>{title}</h2>
      <button type="button" className="m-icon" aria-label="بستن" onClick={onClose}><X size={19}/></button>
    </div>
    {children}
  </dialog>;
}

export function Loading() {
  return <div className="m-skeleton" role="status"><span>در حال دریافت اطلاعات…</span><i/><i/><i/></div>;
}


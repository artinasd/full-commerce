"use client";
import "./merchant.css";
export default function AdminError({reset}:{reset:()=>void}){
  return <div dir="rtl" className="m-app"><div className="m-content"><section className="m-card">
    <h1>دریافت اطلاعات ناموفق بود</h1>
    <p role="alert">اتصال و دسترسی حساب را بررسی کنید.</p>
    <div className="m-row"><button onClick={reset}>تلاش دوباره</button><a href="/admin">پیشخوان</a></div>
  </section></div></div>;
}

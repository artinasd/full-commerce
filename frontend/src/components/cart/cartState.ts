"use client";

import { useSyncExternalStore } from "react";
import { apiFetch, ApiError } from "@/lib/api";
import { store } from "@/lib/store";

export type CartItem = { plan_id:string; quantity:number; name:string; slug:string; single:boolean; customizations?:Record<string,string> };
export const cartEntries = (items:CartItem[]) => items.map(({plan_id,quantity,customizations})=>({plan_id,quantity,customizations}));

export function sameCustomizations(left:CartItem["customizations"]={},right:CartItem["customizations"]={}) {
  return Object.keys(left).length===Object.keys(right).length && Object.entries(left).every(([key,value])=>right[key]===value);
}
type State = { revision:number|null; items:CartItem[]; saved:CartItem[] };
type Snapshot = { state:State|null; error:boolean };

const key = "shopping-cart:" + store.id;
const savedKey = key + ":saved";
const tokenKey = key + ":merge-token";
const maximum = store.commerce.max_cart_units;
const path = "/account/cart";
const initial:Snapshot = {state:null,error:false};
const listeners = new Set<()=>void>();
let snapshot = initial;
let pending:Promise<unknown> = Promise.resolve();
let timer:ReturnType<typeof setInterval> | undefined;

export const countItems = (items:CartItem[]) => items.reduce((sum,row)=>sum+row.quantity,0);

function parse(key:string):CartItem[] {
  try {
    const data:unknown = JSON.parse(localStorage.getItem(key) || "[]");
    return Array.isArray(data) ? data.filter(row=>typeof row?.plan_id === "string" && typeof row.name === "string"
      && typeof row.slug === "string" && Number.isInteger(row.quantity) && row.quantity > 0) : [];
  } catch { return []; }
}

function guest():State {
  return {revision:null,items:parse(key),saved:parse(savedKey)};
}

function snapshotState(state:State|null, error=false) {
  if (JSON.stringify(state)===JSON.stringify(snapshot.state) && error===snapshot.error) return;
  snapshot = {state,error};
  listeners.forEach(listener=>listener());
}

function saveGuest(state:State) {
  localStorage.setItem(tokenKey,crypto.randomUUID());
  localStorage.setItem(key,JSON.stringify(state.items));
  localStorage.setItem(savedKey,JSON.stringify(state.saved));
}

function queue<T>(task:()=>Promise<T>):Promise<T> {
  const next=pending.then(task);
  pending=next.catch(()=>undefined);
  return next;
}

function put(state:State, merge_token?:string):Promise<State> {
  const body = JSON.stringify({
    revision:state.revision,items:cartEntries(state.items),saved:cartEntries(state.saved),merge_token,
  });
  return apiFetch<State>(path,{method:"PUT",body,keepalive:new TextEncoder().encode(body).length<60000});
}

function withSaved(items:CartItem[], row:CartItem):CartItem[] {
  const previous = items.find(item=>item.plan_id===row.plan_id);
  if (!previous) return [...items,row];
  return items.map(item=>item.plan_id===row.plan_id ? {...row,quantity:Math.max(row.quantity,item.quantity)} : item);
}

function merge(state:State, added:CartItem[], saved:CartItem[] = []) {
  const items = state.items.map(row=>({...row}));
  let retained = saved.reduce(withSaved,state.saved);
  let room = Math.max(0,maximum-countItems(items));
  for (const row of added) {
    const current = items.find(item=>item.plan_id===row.plan_id);
    if (current && !sameCustomizations(current.customizations,row.customizations)) {
      retained = withSaved(retained,row);
      continue;
    }
    const prior = current?.quantity || 0;
    const quantity = Math.min(row.single ? 1 : row.quantity, prior+room);
    const increase = Math.max(0, quantity-prior);
    if (increase) {
      if (current) current.quantity+=increase;
      else items.push({...row,quantity});
      room-=increase;
    }
    if (quantity<row.quantity) retained = withSaved(retained,{...row,quantity:row.quantity-quantity});
  }
  return {...state,items,saved:retained};
}

async function load():Promise<State> {
  let account:State;
  try { account = await apiFetch<State>(path); }
  catch(error) {
    if (error instanceof ApiError && error.status===401) return guest();
    throw error;
  }
  const local = guest();
  if (!local.items.length && !local.saved.length) return account;
  const token = localStorage.getItem(tokenKey) || crypto.randomUUID();
  localStorage.setItem(tokenKey,token);
  for (let attempt=0;attempt<3;attempt++) {
    try {
      const merged = await put(merge(account,local.items,local.saved),token);
      if (localStorage.getItem(tokenKey)===token) {
        localStorage.removeItem(key);
        localStorage.removeItem(savedKey);
        localStorage.removeItem(tokenKey);
      }
      return merged;
    } catch (error) {
      if (!(error instanceof ApiError) || error.status!==409 || attempt===2) throw error;
      account = await apiFetch<State>(path);
    }
  }
  return account;
}

export function refreshCart() {
  return queue(async()=>{
    try { snapshotState(await load()); }
    catch { snapshotState(snapshot.state,true); }
  });
}

export function updateCart(edit:(state:State)=>State):Promise<void> {
  return queue(async()=>{
    let before = snapshot.state || await load();
    for (let attempt=0;attempt<3;attempt++) {
      const next = edit(before);
      if (next===before) return snapshotState(before);
      if (next.revision===null) {
        saveGuest(next);
        return snapshotState(next);
      }
      try { return snapshotState(await put(next)); }
      catch(error) {
        if (!(error instanceof ApiError) || error.status!==409 || attempt===2) throw error;
        before = await load();
      }
    }
  });
}

export function restoreItems(items:CartItem[]) {
  return updateCart(state=>merge(state,items));
}

export function moveToSaved(state:State, row:CartItem) {
  return {...state,items:state.items.filter(item=>item.plan_id!==row.plan_id),saved:withSaved(state.saved,row)};
}

function visibleRefresh() {
  if (document.visibilityState==="visible") void refreshCart();
}

function pollAccount() {
  if (snapshot.state?.revision!==null) visibleRefresh();
}

function storageChange(event:StorageEvent) {
  if ([key,savedKey,tokenKey].includes(event.key || "")) visibleRefresh();
}

function subscribe(listener:()=>void) {
  listeners.add(listener);
  if (listeners.size===1) {
    void refreshCart();
    timer=setInterval(pollAccount,20000);
    window.addEventListener("focus",visibleRefresh);
    window.addEventListener("pageshow",visibleRefresh);
    window.addEventListener("storage",storageChange);
  }
  return ()=>{
    listeners.delete(listener);
    if (listeners.size) return;
    clearInterval(timer);
    window.removeEventListener("focus",visibleRefresh);
    window.removeEventListener("pageshow",visibleRefresh);
    window.removeEventListener("storage",storageChange);
  };
}

export function useCartState() {
  return useSyncExternalStore(subscribe,()=>snapshot,()=>initial);
}

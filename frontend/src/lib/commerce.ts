export type Named = {
  id:string; slug:string; name:string; description:string; image:string; icon:string;
  seo_title:string; seo_description:string; sort_order:number; is_active:boolean;
};
export type Category = Named & { parent_id:string|null };
export type Attribute = {
  id:string; slug:string; name:string; kind:"text"|"number"|"boolean"|"select"|"multi"|"color"|"measurement"|"date";
  unit:string; group:string; choices:string[]; sort_order:number;
  comparable:boolean; filterable:boolean; searchable:boolean;
};
export type Navigation = {categories:Category[]; brands:Named[]; collections:Named[]; attributes:Attribute[]};

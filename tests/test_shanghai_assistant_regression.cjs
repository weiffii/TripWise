'use strict';
const assert=require('node:assert/strict');
const api=require('../ai_ds/web_demo/shanghai-engine.js');
const data={...require('../data/demo/shanghai/pois.json'),transport:require('../data/demo/shanghai/transport.json')};
const originalData=JSON.stringify(data);
for(const days of [1,3,5]){
 const options={primary_interests:['museums','history'],secondary_interests:['nature','viewpoints'],days,
  pace:'balanced',start_date:'2026-11-20',day_start:'09:00',day_end:'20:00',budget_cny:10000,
  transport:'mixed',group:{adult:2,child:0,senior:0,pet:0},required_ids:[]};
 const initial=api.planTrip(data,options),snapshot=structuredClone(initial);
 assert.equal(initial.days.length,days);
 for(const check of ['time','budget','opening_hours','no_duplicates'])assert.equal(initial.checks[check],'passed',check);
 const visit=initial.days.find(day=>day.visit_ids.length);
 assert(visit,'A route must include a visit to exercise editing');
 const target=visit.visit_ids[0];
 const edited=api.editTrip(data,options,initial,[{op:'remove_poi',poi_id:target}]);
 assert(!edited.plan.selected_ids.includes(target));
 assert.deepEqual(initial,snapshot,'Editing changed the original plan');
 assert.deepEqual(api.planTrip(data,options),snapshot,'Editing affected a later initial plan');
}
assert.equal(JSON.stringify(data),originalData,'The shared catalog was modified');

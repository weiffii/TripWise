const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

const source = fs.readFileSync(path.join(__dirname, '../../frontend/questionnaire.js'), 'utf8');
const selection = source.slice(source.indexOf('function setRequiredPlace('), source.indexOf('async function loadCityPlaces('));
const preferences = source.slice(source.indexOf('function preferences()'), source.indexOf('function updateSummary()'));

function setup() {
  let focused;
  class Element {
    children = [];
    events = {};
    value = '';
    textContent = '';
    attributes = {};
    dataset = {};
    addEventListener(name, callback) { this.events[name] = callback; }
    setAttribute(name, value) { this.attributes[name] = value; }
    append(...children) { this.children.push(...children); }
    replaceChildren(...children) { this.children = children; }
    focus() { focused = this; }
    click() { if (!this.disabled) this.events.click?.(); }
  }
  const ids = new Map();
  const el = name => {
    if (!ids.has(name)) ids.set(name, new Element());
    return ids.get(name);
  };
  const cities = {
    Москва:{name:'Москва',timezone:'Europe/Moscow',pois:[{id:'park',name:'Парк'},{id:'museum',name:'Музей'}]},
    Шанхай:{name:'Шанхай',timezone:'Asia/Shanghai',pois:[{id:'garden',name:'Сад'}]},
  };
  const cityInput = {value:'Москва'};
  const fetches = [];
  let edits = 0;
  const context = vm.createContext({document:{querySelector:el, createElement:() => new Element()},
    cityInput, currentCity:() => cities[cityInput.value], availableCity:city => Boolean(cities[city.name]),
    requiredPlaces:new Set(), maxRequiredPlaces:20, favoriteItems:null, favoriteLoad:null, favoriteError:false,
    searchInput:el('#required-search'), markEdited:() => edits++, URL,
    fetch:(url, options) => new Promise(resolve => fetches.push({url, options,
      settle:(data, ok = true) => resolve({ok, json:async()=>data})})),
    countryInput:{value:'RU'}, firstWalk:{value:'2026-12-01T09:00'}, lastWalk:{value:'2026-12-01T19:00'},
    form:{elements:{route_priority:{value:'balanced'},budget_amount:{value:'6000'},budget_currency:{value:'RUB'}}},
    travelerTotal:()=>1, travelerCounts:()=>({adults:1,children:0,seniors:0}), selected:()=>[], middleDaySettings:()=>({}),
  });
  vm.runInContext(selection + preferences, context);
  return {el, context, fetches, cityInput, cities, edits:()=>edits, focused:()=>focused};
}

const fixture = [
  {kind:'place',city:'moscow',point:'park',id:'park-card',title:'Парк',image:'/assets/feed/park.jpg'},
  {kind:'route',city:'moscow',id:'public-route',title:'Избранный маршрут'},
  {kind:'place',city:'moscow',id:'unmapped-card',title:'Здание вне каталога',image:'javascript:alert(1)'},
  {kind:'place',city:'shanghai',point:'garden',id:'garden-card',title:'Квартал Юйюань'},
];
const names = app => app.el('#favorites-cards').children.map(card => card.children[1].children[0].textContent);
const button = app => app.el('#favorites-cards').children[0].children[1].children.at(-1);

test('favorites load once and filter places by the current city, even if it changes mid-request', async () => {
  const app = setup();
  app.context.renderPlaces();
  assert.equal(app.fetches.length, 0);
  const pending = app.context.loadFavoritePlaces();
  assert.equal(app.fetches[0].url, '/api/discover/favorites');
  assert.equal(app.fetches[0].options.credentials, 'same-origin');
  app.cityInput.value = 'Шанхай';
  app.context.renderPlaces();
  app.context.loadFavoritePlaces();
  app.fetches[0].settle(fixture);
  await pending;
  assert.equal(app.fetches.length, 1);
  assert.deepEqual(names(app), ['Квартал Юйюань']);
  assert.match(app.el('#favorites-cards').children[0].children[1].children[1].textContent, /точка маршрута — сад/i);
  app.cityInput.value = 'Москва';
  app.context.renderPlaces();
  assert.deepEqual(names(app), ['Парк', 'Здание вне каталога']);
  const unmapped = app.el('#favorites-cards').children[1];
  assert.equal(unmapped.children[0].children[0].textContent, 'Фото пока нет');
  assert.equal(unmapped.children[1].children.length, 2);
  assert.match(unmapped.children[1].children[1].textContent, /нет в каталоге/);
});

test('favorite, search checkbox and removal chip stay synchronized with the route payload', async () => {
  const app = setup();
  const pending = app.context.loadFavoritePlaces();
  app.fetches[0].settle(fixture);
  await pending;
  app.context.renderPlaces();
  button(app).click();
  assert.equal(button(app).attributes['aria-pressed'], 'true');
  assert.equal(app.focused(), button(app));
  assert.equal(app.el('#poi-options').children[0].children[0].checked, true);
  assert.equal(app.el('#selected-places').children[0].textContent, 'Парк ×');
  assert.deepEqual(Array.from(app.context.preferences().required_poi_ids), ['park']);
  assert.equal(app.edits(), 1);
  app.el('#selected-places').children[0].click();
  assert.equal(button(app).attributes['aria-pressed'], 'false');
  const input = app.el('#poi-options').children[0].children[0];
  input.checked = true;
  input.events.change();
  assert.equal(button(app).attributes['aria-pressed'], 'true');
  button(app).click();
  assert.deepEqual(Array.from(app.context.preferences().required_poi_ids), []);
  assert.equal(app.fetches.length, 1);
});

test('a failed favorites request can be retried and does not disable ordinary catalog selection', async () => {
  const app = setup();
  const pending = app.context.loadFavoritePlaces();
  app.fetches[0].settle(null, false);
  await pending;
  assert.equal(app.el('#favorites-retry').hidden, false);
  app.context.renderPlaces();
  assert.equal(app.el('#poi-options').children[0].children[0].disabled, false);
  app.el('#favorites-retry').click();
  const retry = app.context.favoriteLoad;
  app.fetches[1].settle(fixture);
  await retry;
  assert.equal(app.el('#favorites-retry').hidden, true);
  assert.deepEqual(names(app), ['Парк', 'Здание вне каталога']);
  for (let i = 0; i < 20; i++) app.context.requiredPlaces.add(`required-${i}`);
  app.context.renderPlaces();
  assert.equal(button(app).disabled, true);
  assert.match(app.el('#places-note').textContent, /Выбрано 20 мест/);
});

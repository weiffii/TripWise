(() => {
  const root = document.querySelector('#discover-content');
  const params = new URLSearchParams(location.search);
  const api = '/api/discover';
  const make = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  };
  const request = async (path, options) => {
    const response = await fetch(api + path, {cache:'no-store', ...options});
    if (!response.ok) throw Error(response.status === 401 ? 'Войдите в аккаунт, чтобы пользоваться избранным.' : 'Не удалось загрузить данные. Попробуйте ещё раз.');
    return response.json();
  };
  const key = item => item.kind + '/' + encodeURIComponent(item.id);
  const favorites = new Set();
  function picture(item) {
    const frame = make('div', '', 'discover-photo');
    const add = photo => {
      if (!photo) return;
      const image = make('img');
      image.src = photo;
      image.alt = item.title;
      image.loading = 'lazy';
      frame.replaceChildren(image);
    };
    if (item.image) add(item.image);
    else {
      frame.append(make('span', 'Фото пока нет'));
      if (item.point) photoObserver.observe(frame);
      frame.dataset.city = item.city;
      frame.dataset.point = item.point;
      frame.resolvePhoto = add;
    }
    return frame;
  }
  const photoObserver = new IntersectionObserver(entries => {
    entries.forEach(({target, isIntersecting}) => {
      if (!isIntersecting) return;
      photoObserver.unobserve(target);
      const url = '/api/guide/poi/' + encodeURIComponent(target.dataset.point) + '/photos?city=' + encodeURIComponent(target.dataset.city);
      photoQueue = photoQueue.then(async () => {
        if (!target.isConnected) return;
        const response = await fetch(url, {signal: AbortSignal.timeout(12000)});
        if (!response.ok) return;
        const {images} = await response.json();
        const image = images?.[0];
        if (image?.url) {
          target.resolvePhoto(image.url);
          if (image.author) target.append(make('small', [image.author, image.license].filter(Boolean).join(' · ')));
        }
      }).catch(() => {});
    });
  });
  let photoQueue = Promise.resolve();
  const country = ['moscow','shanghai'].includes(params.get('country')) ? params.get('country') : '';
  const paceNames = {balanced:'Смешанный темп', intensive:'Активный отдых', relaxed:'Спокойный отдых'};
  const countries = {moscow:'Россия', shanghai:'Китай'};
  const formatDate = value => new Intl.DateTimeFormat('ru-RU', {dateStyle:'medium',timeZone:'UTC'}).format(new Date(value + 'T12:00:00Z'));
  const datesLabel = item => {
    const dates = item.dates || [];
    return dates.length ? [dates[0], ...dates.slice(-1)].filter((day, i, all) => all.indexOf(day) === i).map(formatDate).join(' — ') : '';
  };
  const seasonOf = date => ['winter','spring','summer','autumn'][Math.floor(Number(date.slice(5,7)) % 12 / 3)];
  function countryLink(city) {
    const link = make('a', countries[city], 'outline-button');
    link.href = '/discover.html?country=' + city;
    return link;
  }

  function heart(item, status, onRemove) {
    const button = make('button', '', 'discover-heart');
    button.type = 'button';
    function show() {
      const active = favorites.has(key(item));
      button.textContent = active ? '♥' : '♡';
      button.setAttribute('aria-pressed', active);
      button.setAttribute('aria-label', (active ? 'Убрать из избранного: ' : 'В избранное: ') + item.title);
    }
    show();
    button.onclick = async () => {
      button.disabled = true;
      try {
        const {enabled} = await request('/favorite/' + key(item) + '?enabled=' + !favorites.has(key(item)), {method:'PUT'});
        if (enabled) favorites.add(key(item)); else favorites.delete(key(item));
        show();
        status.textContent = enabled ? 'Добавлено в избранное.' : 'Убрано из избранного.';
        if (!enabled) onRemove?.();
      } catch (error) { status.textContent = error.message; }
      finally { button.disabled = false; }
    };
    return button;
  }
  function practicalPanel(data = {}) {
    const panel = make('dl', '', 'discover-practical');
    const add = (label, value) => panel.append(make('dt', label), make('dd', value));
    add('Категория', data.category || 'Достопримечательность');
    let hours = data.hours?.replace(/\b(Mo|Tu|We|Th|Fr|Sa|Su)\b/g, day =>
      ({Mo:'Пн',Tu:'Вт',We:'Ср',Th:'Чт',Fr:'Пт',Sa:'Сб',Su:'Вс'})[day]);
    if (hours === '24/7') hours = 'Круглосуточно';
    if (!hours && data.weekly?.[0] && data.weekly.every(window => window?.join('–') === data.weekly[0].join('–'))) {
      hours = 'Ежедневно, ' + data.weekly[0].join('–');
    }
    if (!hours && data.weekly) hours = data.weekly.map((window, i) => {
      const day = ['Пн','Вт','Ср','Чт','Пт','Сб','Вс'][i];
      return day + ': ' + (window ? window.join('–') : 'закрыто');
    }).join(' · ');
    add('Режим работы', hours ? (data.approximate_hours ? 'Ориентир: ' : '') + hours : 'Уточните перед визитом');
    const amount = data.price == null ? 'Данных нет' :
      (data.approximate_price ? '≈ ' : '') + new Intl.NumberFormat('ru-RU', {
        style:'currency', currency:data.currency, maximumFractionDigits:2
      }).format(data.price) + ' / чел.';
    add(data.food ? 'Средний чек' : 'Билет / вход', amount);
    return panel;
  }
  async function render() {
    const status = make('p', '', 'discover-status');
    status.setAttribute('role', 'status');
    try {
      const saved = await request('/favorites').catch(() => null);
      saved?.forEach(item => favorites.add(key(item)));
      if (params.has('item') && document.querySelector('#discover-page')) {
        const id = params.get('item').split(/\/(.*)/s).slice(0,2);
        if (id.length !== 2) throw Error('Публикация не найдена.');
        const item = await request('/item/' + id.map(encodeURIComponent).join('/'));
        const cover = make('div', '', 'discover-cover');
        cover.append(picture(item), heart(item, status));
        const info = make('div', '', 'discover-place-info');
        info.append(make('p', item.location, 'eyebrow'), make('h1', item.title),
          make('p', datesLabel(item) || item.description, 'discover-narrative'), status);
        const credit = make('p', '', 'discover-photo-credit');
        function showCredit(photo) {
          credit.replaceChildren();
          if (!photo?.source_url?.startsWith('https://')) return;
          const source = make('a', photo.author || 'Источник фото'); source.href = photo.source_url;
          credit.append(source);
          if (photo.license_url?.startsWith('https://')) {
            const license = make('a', photo.license); license.href = photo.license_url;
            credit.append(' · ', license);
          }
        }
        const updateGallery = photos => {
          if (!photos?.length) return;
          const frame = cover.querySelector('.discover-photo');
          window.tripWiseGallery?.(cover, photos, photo => {
            const image = make('img');
            image.src = photo.url; image.alt = item.title;
            frame.replaceChildren(image);
            showCredit(photo);
          });
        };
        updateGallery(item.images);
        if (item.point && (item.images?.length || 0) < 2) {
          const url = '/api/guide/poi/' + encodeURIComponent(item.point) + '/photos?city=' + encodeURIComponent(item.city);
          fetch(url).then(r => r.ok ? r.json() : null).then(result => {
            if ((result?.images?.length || 0) > (item.images?.length || 0)) updateGallery(result.images);
          }).catch(() => {});
        }
        info.append(credit);
        const historySources = make('p', '', 'discover-history-sources');
        function showSources(sources) {
          historySources.replaceChildren();
          for (const source of sources || []) {
            if (!source.url?.startsWith('https://')) continue;
            const link = make('a', source.title || 'Источник справки');
            link.href = source.url;
            if (historySources.children.length) historySources.append(' · ');
            historySources.append(link);
          }
        }
        if (item.kind === 'place') {
          info.insertBefore(practicalPanel(item.practical || undefined), info.querySelector('.discover-narrative'));
          info.append(historySources);
          showSources(item.sources);
        }
        const layout = make('article', '', 'discover-place-layout');
        layout.append(cover, info);
        root.append(layout);

        if (item.point && saved && (!item.text_ready || !item.images?.length)) {
          const endpoint = '/item/place/' + encodeURIComponent(item.id);
          const refresh = async () => {
            for (let remaining = 12; remaining > 0; remaining--) {
              await new Promise(resolve => setTimeout(resolve, 5000));
              if (!root.isConnected) return;
              const update = await request(endpoint);
              if (update.images?.length > (item.images?.length || 0)) {
                item.images = update.images;
                updateGallery(update.images);
                if (item.text_ready) return;
              }
              if (update.text_ready) {
                info.querySelector('.discover-narrative').textContent = update.description;
                showSources(update.sources);
                item.text_ready = true;
                status.textContent = '';
                if (item.images?.length) return;
              }
            }
            status.textContent = '';
          };
          void request('/place-content/' + encodeURIComponent(item.id), {method:'POST'})
            .then(() => refresh()).catch(() => {});
        }

        if (item.days) {
          const back = countryLink(item.city);
          back.textContent = '← Все маршруты · ' + countries[item.city];
          const overview = make('section', '', 'public-route-summary');
          overview.append(make('p', 'ПЛАН ПУТЕШЕСТВИЯ', 'eyebrow'),
            make('h2', 'Расписание по дням'),
            make('p', [item.days.length + ' дн.', paceNames[item.pace]].filter(Boolean).join(' · ')));
          const dayTabs = make('div', '', 'discover-tabs');
          const timeline = make('section', '', 'public-route-day');
          function showDay(index) {
            const day = item.days[index];
            timeline.replaceChildren(make('h3', 'День ' + (index + 1) + (day.date ? ' · ' + formatDate(day.date) : '')));
            const list = make('ol', '', 'public-route-stops');
            day.stops.forEach((stop, position) => {
              const row = make('li');
              row.append(make('span', String(position + 1).padStart(2,'0'), 'public-stop-number'),
                make('strong', stop.name));
              if (stop.start) row.append(make('time', [stop.start, stop.end].filter(Boolean).join('–')));
              list.append(row);
            });
            timeline.append(list.children.length ? list : make('p', 'Свободное время'));
            [...dayTabs.children].forEach((button, i) => button.setAttribute('aria-pressed', i === index));
          }
          item.days.forEach((day, index) => {
            const button = make('button', 'День ' + (index + 1), 'outline-button');
            button.type = 'button';
            button.onclick = () => showDay(index);
            dayTabs.append(button);
          });
          overview.append(dayTabs, timeline);
          root.append(back, overview);
          if (item.days.length) showDay(0);
        }
        return;
      }
      const personal = params.has('favorites') && document.querySelector('#discover-page');
      if (personal) root.append(make('h1', 'Избранное'));
      let places = [];
      let offset = 0;
      let placeCity = '';
      let placeCountry = '';
      let searchTerm = '';
      let loading = false;
      const items = personal ? saved || [] : await request('');
      const more = make('button', 'Показать ещё места', 'outline-button discover-more');
      more.type = 'button';
      more.hidden = true;
      if (personal && !saved) status.textContent = 'Войдите в аккаунт, чтобы увидеть избранное.';
      const tabs = make('div', '', 'discover-tabs');
      const grid = make('div', '', country && !personal ? 'discover-route-list' : 'discover-grid');
      let season, pace;
      const controls = make('div', '', 'discover-tabs');
      if (country && !personal) {
        root.append(make('h1', 'Маршруты · ' + countries[country]));
        function filter(label, options) {
          const field = make('label', label + ' ');
          const select = make('select');
          for (const [value, name] of options) {
            const option = make('option', name); option.value = value; select.append(option);
          }
          select.addEventListener('change', draw);
          field.append(select); controls.append(field);
          return select;
        }
        season = filter('Сезон', [['','Все сезоны'],['spring','Весна'],['summer','Лето'],['autumn','Осень'],['winter','Зима']]);
        pace = filter('Темп отдыха', [['','Любой темп'],['balanced','Смешанный'],['intensive','Активный'],['relaxed','Спокойный']]);
      } else if (!personal) {
        controls.classList.add('discover-country-city');
        function selector(label, options) {
          const select = make('select', '', 'discover-filter-pill');
          select.setAttribute('aria-label', label);
          for (const [value, title] of options) {
            const option = make('option', title); option.value = value; select.append(option);
          }
          controls.append(select);
          return select;
        }
        const countrySelect = selector('Страна', [['','Страна'], ...Object.entries(countries)]);
        const citySelect = selector('Город', [['','Город'],['moscow','Москва'],['shanghai','Шанхай']]);
        function resetPlaces() {
          places = []; offset = 0;
          draw();
          void loadPlaces();
        }
        countrySelect.onchange = () => {
          placeCountry = countrySelect.value;
          if (placeCity && placeCountry && placeCity !== placeCountry) citySelect.value = placeCity = '';
          resetPlaces();
        };
        citySelect.onchange = () => {
          placeCity = citySelect.value;
          if (placeCountry && placeCity && placeCountry !== placeCity) countrySelect.value = placeCountry = '';
          resetPlaces();
        };
        const form = make('form', '', 'discover-search');
        form.setAttribute('role', 'search');
        const input = make('input');
        input.type = 'search'; input.maxLength = 100; input.placeholder = 'Название места';
        input.setAttribute('aria-label', 'Название места');
        input.hidden = true;
        const button = make('button', 'Поиск', 'outline-button');
        button.type = 'button';
        button.setAttribute('aria-expanded', 'false');
        button.onclick = () => {
          if (input.hidden) {
            input.hidden = false; button.setAttribute('aria-expanded', 'true'); input.focus();
          } else form.requestSubmit();
        };
        form.onsubmit = event => {
          event.preventDefault();
          searchTerm = input.value.trim();
          if (searchTerm) mode = 'place';
          resetPlaces();
        };
        input.addEventListener('search', () => {
          if (!input.value && searchTerm) form.requestSubmit();
        });
        form.append(input, button); controls.append(form);

      }
      root.append(controls, tabs, status, grid, more);
      async function loadPlaces() {
        if (loading || offset === null) return;
        loading = true; more.disabled = true;
        const city = placeCity || placeCountry;
        const term = searchTerm;
        try {
          const query = new URLSearchParams({offset:String(offset), limit:'30'});
          if (city) query.set('city', city);
          if (term) query.set('q', term);
          const page = await request('/places?' + query);
          if (city === (placeCity || placeCountry) && term === searchTerm) {
            places.push(...page.items);
            offset = page.next_offset ?? null;
            status.textContent = 'Мест в каталоге: ' + page.total.toLocaleString('ru-RU');
            draw();
          }
        } catch (error) { status.textContent = error.message; }
        finally {
          loading = false; more.disabled = false;
          if (city !== (placeCity || placeCountry) || term !== searchTerm) void loadPlaces();
        }
      }
      more.onclick = loadPlaces;
      let mode = personal ? 'route' : 'all';
      const filters = personal ? [['route','Избранные маршруты'],['place','Избранные места']] : [['all','Всё'],['route','Маршруты'],['place','Места']];
      function draw() {
        grid.replaceChildren();
        for (const button of tabs.children) button.setAttribute('aria-pressed', button.dataset.mode === mode);
        more.hidden = Boolean(country || personal || mode === 'route' || offset === null);
        const visible = [...items, ...places].filter(item => (!(placeCity || placeCountry) || item.city === (placeCity || placeCountry)) && (!country || personal ||
          (item.kind === 'route' && item.city === country && (!season.value || item.dates.some(day => seasonOf(day) === season.value))
           && (!pace.value || item.pace === pace.value))) && (mode === 'all' || item.kind === mode) && (!personal || favorites.has(key(item))));
        if (!visible.length) grid.append(make('p', mode === 'route' && !personal ? 'Нет опубликованных маршрутов по этому фильтру.' : searchTerm ? 'Места не найдены. Попробуйте другое название.' : 'Пока здесь пусто.'));
        const seen = new Set();
        visible.forEach((item, index) => {
          const collection = !country && !personal && item.kind === 'route';
          if (collection && seen.has(item.city)) return;
          if (collection) seen.add(item.city);
          const card = make('article', '', 'discover-card');
          const link = make('a');
          link.href = '/discover.html?item=' + encodeURIComponent(item.kind + '/' + item.id);
          if (item.kind === 'route' && !personal && !collection) link.href = '/trip/result?published=' + encodeURIComponent(item.id);
          if (collection) link.href = '/discover.html?country=' + item.city;
          link.append(picture(item), make('small', (item.kind === 'place' ? 'Место · ' : '') + item.location), make('h3', country && !personal ? 'Маршрут ' + (index + 1) : item.title));
          if (!collection && item.dates?.length) link.append(make('p', datesLabel(item), 'discover-dates'));
          if (collection) link.append(make('p', 'Смотреть маршруты ↗', 'discover-dates'));
          if (country && !personal && paceNames[item.pace]) link.append(make('p', paceNames[item.pace], 'discover-dates'));
          card.append(link);

          if (!collection) card.append(heart(item, status, personal ? draw : undefined));
          grid.append(card);
        });
      }
      filters.forEach(([value,title]) => {
        const b = make('button', title, 'outline-button');
        b.type = 'button'; b.dataset.mode = value;
        b.onclick = () => { mode = value; draw(); };
        if (!country || personal) tabs.append(b);
      });
      draw();
      if (!personal && !country) await loadPlaces();
    } catch (error) { status.textContent = error.message; root.append(status); }
  }
  const publish = document.querySelector('#discover-publish');
  const route = params.get('route');
  if (publish && route) {
    const path = '/publish/' + encodeURIComponent(route);
    const status = document.querySelector('#discover-publish-status');
    let active;
    const show = enabled => {
      active = enabled;
      publish.hidden = false;
      publish.textContent = enabled ? 'Убрать из ленты' : 'Опубликовать в ленте';
    };
    request(path).then(({enabled}) => show(enabled)).catch(() => {});
    publish.onclick = async () => {
      if (!active && !confirm('Показать в общей ленте город, даты, темп отдыха и список мест? Места также появятся отдельными карточками.')) return;
      publish.disabled = true;
      try {
        show((await request(path + '?enabled=' + !active, {method:'PUT'})).enabled);
        status.textContent = active ? 'Маршрут опубликован.' : 'Маршрут убран из ленты.';
      } catch (error) { status.textContent = error.message; }
      finally { publish.disabled = false; }
    };
  }
  if (root) void render();
})();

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
      const url = '/api/guide/poi/' + encodeURIComponent(target.dataset.point) + '?city=' + encodeURIComponent(target.dataset.city);
      photoQueue = photoQueue.then(async () => {
        if (!target.isConnected) return;
        const response = await fetch(url, {signal: AbortSignal.timeout(12000)});
        if (!response.ok) return;
        const {image} = await response.json();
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
        const layout = make('article', '', 'discover-place-layout');
        layout.append(cover, info);
        root.append(layout);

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
      const items = personal ? saved || [] : await request('');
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
        controls.append(...Object.keys(countries).map(countryLink));
      }
      root.append(controls, tabs, status, grid);
      let mode = personal ? 'route' : 'all';
      const filters = personal ? [['route','Избранные маршруты'],['place','Избранные места']] : [['all','Всё'],['route','Маршруты'],['place','Места']];
      function draw() {
        grid.replaceChildren();
        for (const button of tabs.children) button.setAttribute('aria-pressed', button.dataset.mode === mode);
        const visible = items.filter(item => (!country || personal ||
          (item.kind === 'route' && item.city === country && (!season.value || item.dates.some(day => seasonOf(day) === season.value))
           && (!pace.value || item.pace === pace.value))) && (mode === 'all' || item.kind === mode) && (!personal || favorites.has(key(item))));
        if (!visible.length) grid.append(make('p', mode === 'route' && !personal ? 'Здесь появятся опубликованные маршруты.' : 'Пока здесь пусто.'));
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

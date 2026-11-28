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
    const response = await fetch(api + path, options);
    if (!response.ok) throw Error(response.status === 401 ? 'Войдите в аккаунт, чтобы пользоваться избранным.' : 'Не удалось загрузить данные. Попробуйте ещё раз.');
    return response.json();
  };
  const key = item => item.kind + '/' + encodeURIComponent(item.id);
  const favorites = new Set();
  function picture(item) {
    const image = make('img');
    image.src = item.image;
    image.alt = item.title;
    image.loading = 'lazy';
    return image;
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
        const id = params.get('item').split('/');
        if (id.length !== 2) throw Error('Публикация не найдена.');
        const item = await request('/item/' + id.map(encodeURIComponent).join('/'));
        const cover = make('div', '', 'discover-cover');
        cover.append(picture(item), heart(item, status));
        root.append(make('p', item.location, 'eyebrow'), make('h1', item.title), cover, make('p', item.description), status);
        item.days?.forEach((stops, index) => {
          const list = make('ol');
          stops.filter(Boolean).forEach(stop => list.append(make('li', stop)));
          root.append(make('h2', 'День ' + (index + 1)), list);
          if (!list.children.length) root.append(make('p', 'Свободное время'));
        });
        return;
      }
      const personal = params.has('favorites') && document.querySelector('#discover-page');
      if (personal) root.append(make('h1', 'Избранное'));
      const items = personal ? saved || [] : await request('');
      if (personal && !saved) status.textContent = 'Войдите в аккаунт, чтобы увидеть избранное.';
      const tabs = make('div', '', 'discover-tabs');
      const grid = make('div', '', 'discover-grid');
      root.append(tabs, status, grid);
      let mode = personal ? 'route' : 'all';
      const filters = personal ? [['route','Избранные маршруты'],['place','Избранные места']] : [['all','Всё'],['route','Маршруты'],['place','Места']];
      function draw() {
        grid.replaceChildren();
        for (const button of tabs.children) button.setAttribute('aria-pressed', button.dataset.mode === mode);
        const visible = items.filter(item => (mode === 'all' || item.kind === mode) && (!personal || favorites.has(key(item))));
        if (!visible.length) grid.append(make('p', mode === 'route' && !personal ? 'Здесь появятся опубликованные маршруты.' : 'Пока здесь пусто.'));
        visible.forEach(item => {
          const card = make('article', '', 'discover-card');
          const link = make('a');
          link.href = '/discover.html?item=' + encodeURIComponent(item.kind + '/' + item.id);
          link.append(picture(item), make('small', (item.kind === 'place' ? 'Место · ' : '') + item.location), make('h3', item.title));
          card.append(link, heart(item, status, personal ? draw : undefined));
          grid.append(card);
        });
      }
      filters.forEach(([value,title]) => {
        const b = make('button', title, 'outline-button');
        b.type = 'button'; b.dataset.mode = value;
        b.onclick = () => { mode = value; draw(); };
        tabs.append(b);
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
      if (!active && !confirm('Показать в общей ленте город и список мест по дням?')) return;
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

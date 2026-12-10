(() => {
  const panel = document.getElementById('trip-panel-tips');
  if (!panel) return;

  const cities = {
    moscow: {name: 'Москва', country: 'Россия'},
    shanghai: {name: 'Шанхай', country: 'Китай'},
  };
  const appIcons = {
    Alipay: 'alipay', WeChat: 'wechat', 'AMap (Gaode Maps)': 'amap', 'Baidu Translate': 'baidu-translate',
    DiDi: 'didi', 'Trip.com': 'tripcom', MetroMan: 'metroman', Dianping: 'dianping', Meituan: 'meituan',
    'Easy Go': 'alipay',
    'Яндекс Карты': 'yandex-maps', 'Яндекс Go': 'yandex-go', 'Метро Москвы': 'moscow-metro',
    'Яндекс Метро': 'yandex-metro', '2ГИС': '2gis', 'Бери заряд': 'beri-zaryad',
    'Яндекс Афиша': 'yandex-afisha', Мосбилет: 'mosbilet.svg', Велобайк: 'velobike.png',
    'Московский транспорт': 'moscow-transport', Островок: 'ostrovok',
  };
  const filterOrder = [
    'Финансы', 'Транспорт', 'Связь и интернет', 'Зарядка телефона',
    'Еда', 'Достопримечательности', 'Безопасность', 'Местные особенности',
  ];
  const byId = id => document.getElementById(id);
  const appsList = byId('city-tips-apps');
  const adviceList = byId('city-tips-advice');
  const filters = byId('city-tips-filters');
  const count = byId('city-tips-count');
  const content = byId('city-tips-content');
  const empty = byId('city-tips-empty');
  let renderedCity;

  function element(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
  }

  function externalLink(link, className) {
    const anchor = element('a', className, link.label);
    anchor.href = link.url;
    anchor.target = '_blank';
    anchor.rel = 'noopener noreferrer';
    return anchor;
  }

  function appCard(app) {
    const card = element('li', 'city-tips-card city-tips-app');
    const heading = element('div', 'city-tips-app-heading');
    const icon = element('img', 'city-tips-app-icon');
    const artwork = appIcons[app.name];
    icon.src = '/assets/city-apps/' + (artwork.includes('.') ? artwork : artwork + '.webp');
    icon.alt = '';
    icon.width = 38;
    icon.height = 38;
    heading.append(icon, element('h4', '', app.name));
    card.append(heading);
    if (app.recommended) {
      card.classList.add('is-recommended');
    }
    if (app.links.length) {
      const links = element('div', 'city-tips-links');
      for (const link of app.links) {
        const anchor = externalLink(link, 'city-tips-app-link');
        anchor.setAttribute('aria-label', app.name + ' · ' + link.label);
        anchor.title = link.label;
        const platform = {'App Store': 'apple', 'Google Play': 'play', 'Скачать': 'download'}[link.label];
        if (platform) {
          const icon = element('span', 'city-tips-store-icon is-' + platform);
          icon.setAttribute('aria-hidden', 'true');
          anchor.replaceChildren(icon);
        }
        links.append(anchor);
      }
      card.append(links);
    }
    const details = element('details', 'city-tips-app-details');
    const toggle = element('summary', 'city-tips-app-toggle', 'Описание');
    toggle.setAttribute('aria-label', 'Описание: ' + app.name);
    details.append(toggle);
    if (app.recommended) details.append(element('span', 'city-tips-tag', 'Установите до поездки'));
    details.append(element('p', '', app.description));
    card.append(details);
    return card;
  }

  function tipCard(tip) {
    const card = element('li', 'city-tips-card city-tips-tip');
    card.dataset.category = tip.category;
    card.append(
      element('span', 'city-tips-tag', tip.category),
      element('h4', '', tip.title),
      element('p', '', tip.description),
    );
    if (tip.source) card.append(externalLink(tip.source, 'city-tips-source'));
    return card;
  }

  function renderTips(tips) {
    const available = new Set(tips.map(tip => tip.category));
    const categories = [
      ...filterOrder.filter(category => available.delete(category)),
      ...available,
    ];
    const buttons = [];
    function apply(category) {
      const results = category ? tips.filter(tip => tip.category === category) : tips;
      for (const {button, value} of buttons) {
        button.setAttribute('aria-pressed', String(value === category));
      }
      adviceList.replaceChildren(...results.map(tipCard));
      count.textContent = 'Показано ' + results.length + ' из ' + tips.length;
    }
    for (const value of ['', ...categories]) {
      const button = element('button', 'city-tips-filter', value || 'Все');
      button.type = 'button';
      button.setAttribute('aria-controls', adviceList.id);
      button.addEventListener('click', () => apply(value));
      buttons.push({button, value});
    }
    filters.replaceChildren(...buttons.map(item => item.button));
    apply('');
  }

  window.renderTripwiseCityTips = city => {
    if (city === renderedCity) return;
    const location = cities[city];
    const data = window.tripwiseCityTips?.[city];
    content.hidden = !location || !data;
    empty.hidden = !content.hidden;
    if (content.hidden) {
      renderedCity = undefined;
      return;
    }
    byId('city-tips-city').textContent = location.country + ', ' + location.name;
    panel.dataset.city = city;
    const apps = data.apps.slice().sort((left, right) => Boolean(right.recommended) - Boolean(left.recommended));
    appsList.replaceChildren(...apps.map(appCard));
    renderTips(data.tips);
    renderedCity = city;
  };
})();

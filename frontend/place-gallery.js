(() => {
  let active = null;
  const safe = value => typeof value === 'string' && /^https:\/\//i.test(value);
  function openPhoto(slides, selected) {
    const dialog = document.createElement('dialog');
    dialog.className = 'place-gallery-dialog';
    dialog.setAttribute('aria-label', 'Просмотр фотографий');
    const image = document.createElement('img');
    const close = document.createElement('button');
    close.type = 'button';
    close.className = 'outline-button';
    close.textContent = 'Закрыть ×';
    close.onclick = () => dialog.close();
    const content = document.createElement('div');
    content.append(image);
    dialog.append(close, content);
    document.body.append(dialog);
    dialog.addEventListener('close', () => dialog.remove(), {once:true});
    window.tripWiseGallery(content, slides, (photo, number) => {
      image.src = photo.url;
      image.alt = 'Фотография места ' + number;
    }, {selected, canOpen:false});
    dialog.addEventListener('keydown', event => {
      const selector = event.key === 'ArrowLeft' ? '[data-gallery-step="-1"]'
        : event.key === 'ArrowRight' ? '[data-gallery-step="1"]' : '';
      if (selector && content.querySelector(selector)) {
        event.preventDefault();
        content.querySelector(selector).click();
      }
    });
    dialog.showModal();
  }
  window.tripWiseGallery = (host, photos, render, {selected, canOpen=true} = {}) => {
    host.querySelector('.place-gallery-nav')?.remove();
    const slides = [...new Map((photos || []).filter(photo => safe(photo?.url))
      .map(photo => [photo.url, photo])).values()];
    const previous = selected || (active?.host === host ? active.url : null);
    let index = Math.max(0, slides.findIndex(photo => photo.url === previous));
    if (!slides.length) return;
    const nav = document.createElement('div');
    nav.className = 'place-gallery-nav';
    nav.setAttribute('aria-label', 'Фотографии места');
    const counter = document.createElement('span');
    counter.setAttribute('aria-live', 'polite');
    const button = (label, symbol, delta) => {
      const element = document.createElement('button');
      element.type = 'button';
      element.className = 'outline-button';
      element.textContent = symbol;
      element.dataset.galleryStep = String(delta);
      element.setAttribute('aria-label', label);
      element.onclick = () => { index = (index + delta + slides.length) % slides.length; show(); };
      return element;
    };
    function show() {
      active = {host, url:slides[index].url};
      counter.textContent = (index + 1) + ' / ' + slides.length;
      render(slides[index], index + 1);
    }
    if (slides.length > 1) nav.append(button('Предыдущее фото', '←', -1), counter, button('Следующее фото', '→', 1));
    if (canOpen) {
      const zoom = document.createElement('button');
      zoom.type = 'button';
      zoom.className = 'outline-button';
      zoom.textContent = 'Увеличить фото';
      zoom.onclick = () => openPhoto(slides, slides[index].url);
      nav.append(zoom);
    }
    host.append(nav);
    show();
  };
})();

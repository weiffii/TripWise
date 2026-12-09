const photoScenes = document.querySelector('.city-scenes');
const pausePhotos = document.querySelector('#pause-scenes');
const reducePhotoMotion = window.matchMedia('(prefers-reduced-motion: reduce)');

function loadPhotoScene(scene) {
  if (!scene?.dataset.photo || scene.style.backgroundImage) return;
  scene.style.backgroundImage = `url("/assets/home-photos/${scene.dataset.photo}")`;
}

function preparePhotoScenes() {
  if (reducePhotoMotion.matches) return;
  loadPhotoScene(photoScenes.firstElementChild.nextElementSibling);
  photoScenes.classList.add('ready');
}

photoScenes.addEventListener('animationstart', event => {
  if (event.animationName === 'city-fade') loadPhotoScene(event.target.nextElementSibling);
});

pausePhotos.addEventListener('click', () => {
  const paused = photoScenes.classList.toggle('paused');
  pausePhotos.setAttribute('aria-pressed', String(paused));
  pausePhotos.textContent = paused ? 'Продолжить анимацию' : 'Приостановить анимацию';
});

reducePhotoMotion.addEventListener('change', preparePhotoScenes);
preparePhotoScenes();

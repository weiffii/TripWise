# Визуальные ресурсы

`moscow-sunset.jpg` — фотография «Sunset over Moscow City», Юрий Д.К., CC BY 4.0.
Источник: https://commons.wikimedia.org/wiki/File:Sunset_over_Moscow_City.jpg
Лицензия: https://creativecommons.org/licenses/by/4.0/
Файл получен координатором; в CSS применяется кадрирование background-size: cover и поверх фотографии наложен затемняющий градиент для читаемости. Ссылка на автора и лицензию размещена в footer всех трёх страниц.

`moscow-panorama.svg` — декоративная авторская иллюстрация городского силуэта, созданная Frontend Agent. Используется как локальный запасной фон. Это иллюстрация, а не карта или доказательство существования туристического маршрута.

Изображения обслуживаются локально сервером TripWise. Удалённые шрифты, UI-библиотеки и фото-API не подключены.

## Фотографии главной

На главной показываются 23 фотографии из подборки пользователя в формате WebP. Снимки загружаются по мере смены кадров. Кнопка позволяет приостановить смену кадров. При включённой настройке уменьшения движения остаётся фотография Байкала.

## Другие визуальные ресурсы

- `paris-sunset.jpg`: «Paris sunset», Zinneke, CC BY-SA 3.0. Источник https://commons.wikimedia.org/wiki/File:Paris_sunset.JPG . Лицензия https://creativecommons.org/licenses/by-sa/3.0/ . JPEG сохранён без изменений; в CSS применяется кадрирование, цветовой фильтр и затемнение.
- `istanbul-panorama.jpg`: Hunanuk, CC0. Источник https://commons.wikimedia.org/wiki/File:Istanbulpanorama.jpg . JPEG сохранён без изменений; кадрирование и цветовой фильтр выполняет CSS.
- `pace-calm.svg`, `pace-mixed.svg`, `pace-active.svg`: авторские декоративные иллюстрации Frontend Agent для карточек отдыха. Не фотографии и не туристические данные.

`travel-landscape.svg` — авторская нейтральная иллюстрация путешествия, созданная Frontend Agent; не изображает конкретный город. Для направлений без локального фото показывается она, а не фотография другого города.

`card-*.svg` — авторские декоративные иллюстрации Frontend Agent для разделов анкеты, интересов, транспорта и компании. Это стилизованные картинки, не фотографии достопримечательностей и не источник туристических данных.

`shanghai-skyline.svg` — авторская декоративная иллюстрация Шанхая, созданная Frontend Agent. Не фотография и не карта. Используется в общей визуальной палитре с московской фотографией.

`moscow-skyline.svg` — оригинальная векторная иллюстрация TripWise с силуэтами Кремля и собора Василия Блаженного.

`travel-atlas.json` — упрощённые контуры для карты сохранённых поездок:
- страны: [Natural Earth v5.1.2, Admin 0, 1:110m](https://github.com/nvkelso/natural-earth-vector/tree/v5.1.2/geojson), [public domain](https://www.naturalearthdata.com/about/terms-of-use/);
- Москва и Шанхай: [geoBoundaries gbOpen, ADM1](https://www.geoboundaries.org/api.html), снимок `9469f09`; [метаданные России](https://www.geoboundaries.org/api/current/gbOpen/RUS/ADM1/) — © OpenStreetMap contributors, Wambacher, ODbL 1.0; [метаданные Китая](https://www.geoboundaries.org/api/current/gbOpen/CHN/ADM1/) — Wikimedia Commons, public domain по метаданным поставщика;
- контуры преобразованы в SVG-пути с округлением. Карта служит для отметок поездок и не предназначена для навигации.

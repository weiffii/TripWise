"""Ручные привязки фотографий к точным идентификаторам каталога."""
YU_GARDEN = {
    'url': 'https://upload.wikimedia.org/wikipedia/commons/thumb/4/4c/Yu_Garden_Shanghai_November_2017_011.jpg/960px-Yu_Garden_Shanghai_November_2017_011.jpg',
    'source_url': 'https://commons.wikimedia.org/wiki/File:Yu_Garden_Shanghai_November_2017_011.jpg',
    'author': 'King of Hearts',
    'license': 'CC BY-SA 4.0',
    'license_url': 'https://creativecommons.org/licenses/by-sa/4.0/',
}
TOLSTOY_MUSEUM = {
    'url': 'https://upload.wikimedia.org/wikipedia/commons/f/fb/Prechistenka_tolstoy_museum.jpg',
    'source_url': 'https://commons.wikimedia.org/wiki/File:Prechistenka_tolstoy_museum.jpg',
    'author': 'NVO',
    'license': 'CC BY-SA 2.5',
    'license_url': 'https://creativecommons.org/licenses/by-sa/2.5/',
}
PHOTOS = {('moscow', 'moscow-cultural-104'): TOLSTOY_MUSEUM, ('shanghai', 'shanghai-demo:yu-garden'): YU_GARDEN}


def place_photo(city, poi_id):
    return PHOTOS.get((city, poi_id))


def commons_photo(filename, author, version):
    from hashlib import md5
    from urllib.parse import quote
    digest = md5(filename.encode()).hexdigest()
    encoded = quote(filename)
    return {'url': f'https://upload.wikimedia.org/wikipedia/commons/{digest[0]}/{digest[:2]}/{encoded}',
            'source_url': f'https://commons.wikimedia.org/wiki/File:{encoded}',
            'author': author, 'license': f'CC BY-SA {version}',
            'license_url': f'https://creativecommons.org/licenses/by-sa/{version}/'}


EXTRAS = {
    ('shanghai', 'shanghai-demo:history-museum'): [
        commons_photo('Shanghai_City_History_Museum_from_west_side.jpg', 'そらみみ', '4.0'),
        commons_photo('Shanghai_History_Museum_20181021.jpg', 'Simon Wade', '4.0'),
    ],
    ('shanghai', 'shanghai-demo:m50'): [
        commons_photo('201703_M50_Creative_Park.jpg', 'MNXANL', '4.0'),
        commons_photo('M50_Entrance.jpg', 'Marshmack', '4.0'),
    ],
    ('shanghai', 'shanghai-demo:yu-garden'): [
        commons_photo('Yu_Garden_Shanghai_November_2017_015.jpg', 'King of Hearts', '4.0')],
    ('moscow', 'moscow-cultural-104'): [
        commons_photo('Prechistenka,_11_home.jpg', 'Sirinn', '3.0')],
}


def place_gallery(city, poi_id, story=None):
    story = story or {}
    candidates = [story.get('image'), place_photo(city, poi_id), *EXTRAS.get((city, poi_id), ()),
                  *(story.get('images') or [])]
    unique = {}
    for image in candidates:
        if image and image.get('url'):
            unique.setdefault(image['url'], image)
    return list(unique.values())[:8]

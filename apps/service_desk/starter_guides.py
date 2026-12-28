"""The help guides that come with the app, kept as text files in guides/.

Added once, by a migration. After that they belong to HR, who edit or archive them in
the Knowledge Base, so nothing here may overwrite them.
"""
from pathlib import Path

FOLDER = Path(__file__).parent / 'guides'


def read_guides():
    for path in sorted(FOLDER.glob('*.md')):
        header, _, content = path.read_text(encoding='utf-8').partition('\n\n')
        fields = (line.partition(':') for line in header.splitlines())
        yield {'slug': path.stem, 'content': content.strip(), **{key: value.strip() for key, _, value in fields}}


def add_guides(Category, Article, now):
    for guide in read_guides():
        if Article.objects.filter(slug=guide['slug']).exists():
            continue
        name = guide.pop('category')
        category = Category.objects.filter(name=name).first() or Category.objects.create(name=name)
        Article.objects.create(category=category, status='PUBLISHED', published_at=now, **guide)

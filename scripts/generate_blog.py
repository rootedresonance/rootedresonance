#!/usr/bin/env python3 

"""Blog generator. Tina edits content/blog/*.json only; this writes the HTML.

published:false does not hide a post, it removes it: the file is deleted from
disk and dropped from the sitemap, so the URL genuinely 404s.

Each post's "content" is a list of blocks. Two formats are accepted so old and
new posts both work:
  - new (Tina "Post" list, no markdown needed): {"_template": "paragraph"|"heading"|"quote", "text": "..."}
  - legacy (plain string): "## text" -> heading, "> text" -> pull quote, anything else -> paragraph

A post that is missing optional fields (meta description, reading time, a
formatted date, etc.) still renders correctly: sensible values are filled in
automatically instead of crashing the whole site build. A single post with a
genuine problem (bad JSON, empty body, etc.) is skipped with a warning rather
than taking every other post down with it.
"""
import os, json, glob, re, html, sys, traceback

ROOT = os.path.join(os.path.dirname(__file__), '..')
BASE = "https://rootedresonancetherapy.com/"
TEMPLATE_SRC = os.path.join(ROOT, 'blog-adaptation.html')

STAGE_NUMERALS = {"Awaken": "I", "Understand": "II", "Reconnect": "III",
                  "Become": "IV", "Relate": "V"}

# Each post closes with a pointer to the offering that matches its stage, so
# readers who recognize themselves have a next step and search engines see
# the post and the service page as related. Posts with no stage get the
# general version.
RELATED = {
    "Awaken": ('If something here landed, the first step is small: '
               '<a class="link" href="/contact">send a short note</a>. You do not need to know '
               'which offering you want. See <a class="link" href="/services">all offerings</a> '
               'if you would like to look around first.'),
    "Understand": ('This is the ground we cover in <a class="link" href="/somatic-therapy">somatic '
                   'therapy</a>, by telehealth for residents of Ohio, Arizona and Colorado. '
                   'The first step is a <a class="link" href="/contact">short conversation</a>, at no cost.'),
    "Become": ('This is the ground we cover in <a class="link" href="/somatic-therapy">somatic '
               'therapy</a>, by telehealth for residents of Ohio, Arizona and Colorado. '
               'The first step is a <a class="link" href="/contact">short conversation</a>, at no cost.'),
    "Reconnect": ('If talking is not the way in right now, <a class="link" href="/sound-healing">sound '
                  'healing</a> and <a class="link" href="/breathwork">breathwork</a> work on this '
                  'directly. Both are wellness services, open to anyone. If you are in Ohio, Arizona '
                  'or Colorado and want therapy, <a class="link" href="/somatic-therapy">somatic '
                  'therapy</a> picks up the same thread.'),
    "Relate": ('Most of what happens in <a class="link" href="/relational-therapy">relational '
               'therapy</a> looks like this, for people in relationships of any shape and people '
               'between them. Therapy is by telehealth for residents of Ohio, Arizona and Colorado. '
               '<a class="link" href="/workshops">Workshops</a> are open to anyone.'),
}
RELATED_DEFAULT = ('Annie Memmott, LPC, offers <a class="link" href="/somatic-therapy">somatic</a> and '
                   '<a class="link" href="/relational-therapy">relational therapy</a> by telehealth in '
                   'Ohio, Arizona and Colorado. <a class="link" href="/contact">Reach out</a> to start '
                   'with a short conversation.')
# A post can override its stage pointer when a closer match exists.
RELATED_BY_SLUG = {
    "boundaries-are-not-walls": ('If saying no still feels like betrayal, that is the ground we cover in '
                                 '<a class="link" href="/people-pleasing-therapy">therapy for people pleasing</a>, '
                                 'and in <a class="link" href="/relational-therapy">relational therapy</a> when it is '
                                 'happening inside a relationship. Both are by telehealth for residents of Ohio, '
                                 'Arizona and Colorado. <a class="link" href="/workshops">Workshops</a> are open to anyone.'),
}
SERVICE_CRUMB = {"Understand": ("Somatic Therapy", "somatic-therapy"),
                 "Become": ("Somatic Therapy", "somatic-therapy"),
                 "Reconnect": ("Sound Healing", "sound-healing"),
                 "Relate": ("Relational Therapy", "relational-therapy")}
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def esc(s):
    return html.escape(s, quote=True)


def short_date(date_str):
    """'2026-08-07' -> 'Aug 7, 2026'. Falls back to the raw string if it isn't
    a plain YYYY-MM-DD (so a hand-typed date still shows *something*)."""
    try:
        y, m, d = date_str.split('-')
        return "%s %d, %s" % (MONTHS[int(m) - 1], int(d), y)
    except Exception:
        return date_str


def long_date(date_str):
    """'2026-08-07' -> 'August 7, 2026', for the byline. Same fallback idea."""
    try:
        y, m, d = date_str.split('-')
        full_months = ["January", "February", "March", "April", "May", "June",
                       "July", "August", "September", "October", "November", "December"]
        return "%s %d, %s" % (full_months[int(m) - 1], int(d), y)
    except Exception:
        return date_str


def estimate_reading_time(blocks):
    """~200 words/minute, minimum 1 min. Only used when the field is left blank."""
    words = 0
    for b in blocks:
        text = b['text'] if isinstance(b, dict) else b
        words += len(text.split())
    minutes = max(1, round(words / 200))
    return "%d min" % minutes


def normalize_blocks(raw_blocks):
    """Turn either block format into a uniform list of (kind, text) tuples.
    Also recovers gracefully if someone pastes a whole post into one legacy
    string block: embedded '## '/'> ' markers and run-on sentences (no blank
    line between paragraphs) are split back apart instead of showing up as
    literal '##'/'>' on the page."""
    out = []
    for b in raw_blocks:
        if isinstance(b, dict):
            kind = b.get('_template', 'paragraph')
            text = (b.get('text') or '').strip()
            if text:
                out.append((kind, text))
            continue

        # legacy plain-string block. Recover multiple paragraphs pasted into
        # a single box: split on newlines, on any '## '/'> ' that appears
        # even mid-string, and on run-on sentence boundaries with no space.
        s = str(b).replace('### ', '## ')
        for part in re.split(r'(?=##\s|>\s)', s):
            part = part.strip()
            if not part:
                continue
            if part.startswith('## '):
                rest = part[3:]
                m = re.search(r',(?=[A-Z])|\n', rest)
                head, remainder = (rest[:m.start()], rest[m.end():]) if m else (rest, '')
                out.append(('heading', head.rstrip('.,').strip()))
                pieces = remainder
            elif part.startswith('> '):
                rest = part[2:]
                m = re.search(r',(?=[A-Z])|\n', rest)
                quote, remainder = (rest[:m.start()], rest[m.end():]) if m else (rest, '')
                out.append(('quote', quote.rstrip('.,').strip()))
                pieces = remainder
            else:
                pieces = part
            for p in re.split(r'\n+|(?<=[.!?]),(?=[A-Z])|(?<=[a-z][.!?])(?=[A-Z])', pieces):
                p = p.strip().rstrip(',').strip()
                if p:
                    out.append(('paragraph', p))
    return out


def render_body(raw_blocks):
    out, first = [], True
    for kind, text in normalize_blocks(raw_blocks):
        if kind == 'heading':
            out.append('    <h2>%s</h2>' % esc(text))
            first = False
        elif kind == 'quote':
            out.append('    <blockquote>%s</blockquote>' % esc(text))
            first = False
        else:
            cls = ' class="drop"' if first else ''
            out.append('    <p%s>%s</p>' % (cls, esc(text)))
            first = False
    return '\n\n'.join(out)


def load():
    posts = []
    for f in sorted(glob.glob(os.path.join(ROOT, 'content/blog/*.json'))):
        try:
            p = json.load(open(f, encoding='utf-8'))
        except Exception as e:
            print('  SKIPPED (invalid JSON):', f, '-', e)
            continue
        p.setdefault('slug', os.path.splitext(os.path.basename(f))[0])
        p['_source'] = f
        posts.append(p)
    posts.sort(key=lambda p: p.get('date', ''), reverse=True)
    return posts


SHELL = None
def shell():
    """Reuse the existing post page as the chrome, so the design cannot drift."""
    global SHELL
    if SHELL is None:
        SHELL = open(TEMPLATE_SRC, encoding='utf-8').read()
    return SHELL


def fill_defaults(p):
    """Every field here is optional in Tina. If Annie leaves one blank, fill
    in something sensible instead of crashing the build or showing nothing."""
    p.setdefault('author', 'Annie Memmott, LPC')
    if not p.get('dateLabel'):
        p['dateLabel'] = long_date(p.get('date', ''))
    if not p.get('stageLabel') and p.get('stage'):
        numeral = STAGE_NUMERALS.get(p['stage'], '')
        p['stageLabel'] = ('Stage %s - %s' % (numeral, p['stage'])) if numeral else p['stage']
    p.setdefault('stageLabel', '')
    if not p.get('readingTime'):
        p['readingTime'] = estimate_reading_time(p.get('content', []))
    if not p.get('metaDescription'):
        p['metaDescription'] = p.get('excerpt', p.get('title', ''))
    return p


def render_title_html(p):
    """Builds the big headline's HTML. Annie never types HTML: if she added
    lines in the 'Break the title into lines' list, each one is escaped and
    joined with <br> here. If she left it empty, the plain Title is used."""
    lines = [l.strip() for l in (p.get('titleLines') or []) if isinstance(l, str) and l.strip()]
    if lines:
        return '<br>'.join(esc(l) for l in lines)
    return esc(p.get('title', ''))


def build_post(p):
    p = fill_defaults(p)
    s = shell()
    title = p['title'].rstrip('.')
    full = f"{title} | Rooted Resonance"
    if len(full) > 60:  # Google truncates around 60; keep the post title whole instead
        full = title
    url = BASE + p['slug']
    s = re.sub(r'<title>.*?</title>', '<title>%s</title>' % esc(full), s, flags=re.S)
    for attr in ('name="description"', 'property="og:description"', 'name="twitter:description"'):
        s = re.sub(r'<meta %s content="[^"]*">' % re.escape(attr),
                   '<meta %s content="%s">' % (attr, esc(p['metaDescription'])), s)
    for attr in ('property="og:title"', 'name="twitter:title"'):
        s = re.sub(r'<meta %s content="[^"]*">' % re.escape(attr),
                   '<meta %s content="%s">' % (attr, esc(full)), s)
    s = re.sub(r'<link rel="canonical" href="[^"]*">', '<link rel="canonical" href="%s">' % url, s)
    s = re.sub(r'<meta property="og:url" content="[^"]*">', '<meta property="og:url" content="%s">' % url, s)
    s = re.sub(r'<meta property="og:type" content="[^"]*">', '<meta property="og:type" content="article">', s)

    # Structured data is rebuilt whole for every post, so no field can carry
    # over from the page used as the shell.
    posting = {
        "@context": "https://schema.org", "@type": "BlogPosting",
        "headline": p['title'], "description": p['metaDescription'],
        "image": BASE + "media/annie-canyon.jpg",
        "url": url, "mainEntityOfPage": url,
        "datePublished": p['date'], "dateModified": p.get('updated') or p['date'],
        "author": {"@type": "Person", "name": "Annie Memmott", "honorificSuffix": "LPC",
                   "url": BASE + "about"},
        "publisher": {"@type": "Organization", "@id": BASE + "#practice",
                      "name": "Rooted Resonance Coaching & Therapy",
                      "logo": {"@type": "ImageObject", "url": BASE + "media/logo-full.png"}},
    }
    if p.get('stage') in SERVICE_CRUMB:
        posting["about"] = {"@type": "Service", "name": SERVICE_CRUMB[p['stage']][0],
                            "url": BASE + SERVICE_CRUMB[p['stage']][1]}
    crumbs = {
        "@context": "https://schema.org", "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Home", "item": BASE},
            {"@type": "ListItem", "position": 2, "name": "Journal", "item": BASE + "blog"},
            {"@type": "ListItem", "position": 3, "name": title, "item": url},
        ],
    }
    ld = ('<script type="application/ld+json">%s</script>\n<script type="application/ld+json">%s</script>'
          % (json.dumps(posting, ensure_ascii=False, separators=(',', ':')),
             json.dumps(crumbs, ensure_ascii=False, separators=(',', ':'))))
    s = re.sub(r'(?:<script type="application/ld\+json">.*?</script>\s*)+',
               lambda _: ld + '\n', s, count=1, flags=re.S)

    header = (
      '<header class="post">\n  <div class="wrap col">\n'
      '    <div class="crumb"><a href="/blog">Journal</a> &nbsp;/&nbsp; %s</div>\n'
      '    <h1>%s</h1>\n    <div class="byline">\n      <span>%s</span>\n'
      '      <span>%s</span>\n    </div>\n  </div>\n</header>'
      % (esc(p.get('stageLabel', '')), render_title_html(p),
         esc(p.get('author', 'Annie Memmott, LPC')), esc(p.get('dateLabel', p['date'])))
    )
    s = re.sub(r'<header class="post">.*?</header>', lambda _: header, s, flags=re.S)

    endnote = ''
    if p.get('endnoteTitle') and p.get('endnoteBody'):
        endnote = ('\n\n    <div class="rule"></div>\n\n    <div class="endnote">\n'
                   '      <div class="k">%s</div>\n      <p>%s</p>\n    </div>'
                   % (esc(p['endnoteTitle']), esc(p['endnoteBody'])))
    related = ('\n\n    <p class="related">%s</p>'
               % RELATED_BY_SLUG.get(p['slug'], RELATED.get(p.get('stage', ''), RELATED_DEFAULT)))
    article = ('<article>\n  <div class="wrap col">\n%s%s%s\n  </div>\n</article>'
               % (render_body(p['content']), endnote, related))
    s = re.sub(r'<article>.*?</article>', lambda _: article, s, flags=re.S)
    return s


LIST_ENTRY = ('      <a class="entry" href="/{slug}">\n'
              '        <span class="meta">{meta}</span>\n'
              '        <div>\n          <h2>{title}</h2>\n          <p>{excerpt}</p>\n        </div>\n'
              '        <span class="arw">&rarr;</span>\n      </a>')


def build_index(live):
    idx = os.path.join(ROOT, 'blog.html')
    s = open(idx, encoding='utf-8').read()
    if live:
        entries = '\n\n'.join(LIST_ENTRY.format(
            slug=p['slug'],
            meta=esc(('%s - %s' % (short_date(p['date']), p.get('readingTime', ''))).strip(' -')),
            title=esc(p['title']), excerpt=esc(p.get('excerpt', ''))) for p in live)
        soon = '<div class="soon rv"><span class="dot"></span> More entries as they\'re written.</div>'
    else:
        entries = ''
        soon = '<div class="soon rv"><span class="dot"></span> First entry coming soon.</div>'
    block = ('<div class="list rv">\n%s\n    </div>\n\n    %s' % (entries, soon))
    s = re.sub(r'<div class="list rv">.*?<div class="soon rv">.*?</div>',
               lambda _: block, s, flags=re.S)
    open(idx, 'w', encoding='utf-8').write(s)


def update_sitemap(live):
    f = os.path.join(ROOT, 'sitemap.xml')
    s = open(f, encoding='utf-8').read()
    urls = '\n'.join(
        '<url><loc>%s%s</loc><lastmod>%s</lastmod><changefreq>monthly</changefreq>'
        '<priority>0.6</priority></url>' % (BASE, p['slug'], p['date']) for p in live)
    block = '<!-- blog:start -->\n%s\n<!-- blog:end -->' % urls
    if '<!-- blog:start -->' in s:
        s = re.sub(r'<!-- blog:start -->.*?<!-- blog:end -->', lambda _: block, s, flags=re.S)
    else:
        # first run: drop any hand-written post URLs, then insert the managed block
        s = re.sub(r'\s*<url><loc>[^<]*blog-[^<]*</loc>.*?</url>', '', s, flags=re.S)
        s = s.replace('</urlset>', block + '\n</urlset>')
    open(f, 'w', encoding='utf-8').write(s)


def main():
    posts = load()
    candidates = [p for p in posts if p.get('published')]

    live = []
    for p in candidates:
        try:
            html_out = build_post(p)
        except Exception as e:
            # One bad post must never take the whole site down. Skip it,
            # print exactly what went wrong, and keep building everything else.
            print('  SKIPPED (failed to render):', p.get('_source', p.get('slug')))
            print('    ', type(e).__name__, e)
            traceback.print_exc()
            continue
        open(os.path.join(ROOT, p['slug'] + '.html'), 'w', encoding='utf-8').write(html_out)
        print('  wrote', p['slug'] + '.html')
        live.append(p)

    # unpublishing (or a post that failed to render) must remove the URL, not merely unlink it
    published_slugs = {p['slug'] for p in live}
    for p in posts:
        if p['slug'] not in published_slugs:
            f = os.path.join(ROOT, p['slug'] + '.html')
            if os.path.exists(f):
                os.remove(f)
                print('  removed', p['slug'] + '.html')

    build_index(live)
    update_sitemap(live)
    print('blog: %d published, %d total' % (len(live), len(posts)))


if __name__ == '__main__':
    main()

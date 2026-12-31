import markdown
import nh3
from markdown.extensions import Extension
from markupsafe import Markup


class NoRawHtml(Extension):
    def extendMarkdown(self, md: markdown.Markdown) -> None:
        md.preprocessors.deregister("html_block")
        md.inlinePatterns.deregister("html")


_SANITIZER = nh3.Cleaner(
    tags={
        "a", "blockquote", "br", "code", "em", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "li",
        "ol", "p", "pre", "strong", "table", "tbody", "td", "th", "thead", "tr", "ul",
    },
    attributes={"a": {"href", "title"}, "ol": {"start"}},
    url_schemes={"http", "https", "mailto"},
    link_rel="noopener noreferrer",
)


def render_markdown(content: str) -> Markup:
    rendered = markdown.markdown(content, extensions=[NoRawHtml(), "fenced_code", "tables"])
    return Markup(_SANITIZER.clean(rendered))

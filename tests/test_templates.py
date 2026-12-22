from pathlib import Path
from jinja2 import Environment, FileSystemLoader


def test_all_templates_compile():
    template_dir = Path(__file__).parents[1] / "app" / "templates"
    env = Environment(loader=FileSystemLoader(str(template_dir)), autoescape=True)
    for template in template_dir.glob("*.html"):
        env.get_template(template.name)

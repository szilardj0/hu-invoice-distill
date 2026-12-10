"""Turn four small open-source HTML invoice templates into test-set templates.

Each keeps its original <head> (styles; remote fonts and logos removed) and its body markup and
classes; labels are translated to Hungarian and sample values replaced by Jinja tags of the
shared context (templates_external/README.md). Where a template has fewer columns than an
invoice needs, the extra values go into the same cell, as a user of that template would do.

Usage: uv run python scripts/adapt_html_templates.py <downloads dir> templates_external
"""

import re
import sys
from pathlib import Path

SELLER_EXTRA = """{% if seller.tax_number %}Adószám: {{ seller.tax_number }}<br />{% endif %}
{% if seller.eu_vat_number %}Közösségi adószám: {{ seller.eu_vat_number }}<br />{% endif %}
{% if seller.bank_account %}Bankszámla: {{ seller.bank_account }}<br />{% endif %}"""
BUYER_EXTRA = """{% if buyer.tax_number %}Adószám: {{ buyer.tax_number }}<br />{% endif %}
{% if buyer.eu_vat_number %}Közösségi adószám: {{ buyer.eu_vat_number }}<br />{% endif %}
{% if buyer.bank_account %}Bankszámla: {{ buyer.bank_account }}<br />{% endif %}"""
NOTES = """{% for n in notes %}{{ n }}<br />{% endfor %}"""

SPARKSUITE = """	<body>
		<div class="invoice-box">
			<table cellpadding="0" cellspacing="0">
				<tr class="top">
					<td colspan="2">
						<table>
							<tr>
								<td class="title">{{ title }}</td>

								<td>
									Számla #: {{ invoice_number }}<br />
									Kelt: {{ issue_date }}<br />
									{% if delivery_date %}Teljesítés: {{ delivery_date }}<br />{% endif %}
									{% if due_date %}Esedékes: {{ due_date }}{% endif %}
								</td>
							</tr>
						</table>
					</td>
				</tr>

				<tr class="information">
					<td colspan="2">
						<table>
							<tr>
								<td>
									{{ seller.name }}<br />
									{% for line in seller.address_lines %}{{ line }}<br />{% endfor %}
									SELLER_EXTRA
								</td>

								<td>
									{{ buyer.name }}<br />
									{% for line in buyer.address_lines %}{{ line }}<br />{% endfor %}
									BUYER_EXTRA
								</td>
							</tr>
						</table>
					</td>
				</tr>

				{% if payment %}
				<tr class="heading">
					<td>Fizetés</td>

					<td></td>
				</tr>

				<tr class="details">
					<td>Fizetési mód: {{ payment }}</td>

					<td>Pénznem: {{ currency }}</td>
				</tr>
				{% endif %}

				<tr class="heading">
					<td>Tétel</td>

					<td>Ár</td>
				</tr>

				{% for item in items %}
				<tr class="item{% if loop.last %} last{% endif %}">
					<td>{{ item.description }}<br />
						{{ item.quantity }} {{ item.unit or "" }} × {{ item.unit_price }}, ÁFA {{ item.vat_rate }}</td>

					<td>{{ item.net }}{% if item.vat %} + {{ item.vat }}{% endif %}{% if item.gross %} = {{ item.gross }}{% endif %}</td>
				</tr>
				{% endfor %}

				<tr class="total">
					<td></td>

					<td>Nettó: {{ total_net }} {{ currency }}<br />ÁFA: {{ total_vat }} {{ currency }}<br />Összesen: {{ total_gross }} {{ currency }}</td>
				</tr>
			</table>
			{% if notes %}<p>NOTES</p>{% endif %}
		</div>
	</body>
</html>
"""

INAMBE = """	<body>
		<div class="container">
			<div class="inv-title">
				<h1>{{ title }} # {{ invoice_number }}</h1>
			</div>
			<div class="inv-header">
				<div>
					<h2>{{ seller.name }}</h2>
					<ul>
						{% for line in seller.address_lines %}<li>{{ line }}</li>{% endfor %}
						{% if seller.tax_number %}<li>Adószám: {{ seller.tax_number }}</li>{% endif %}
						{% if seller.eu_vat_number %}<li>Közösségi adószám: {{ seller.eu_vat_number }}</li>{% endif %}
						{% if seller.bank_account %}<li>Bankszámla: {{ seller.bank_account }}</li>{% endif %}
					</ul>
					<h2>{{ buyer.name }}</h2>
					<ul>
						{% for line in buyer.address_lines %}<li>{{ line }}</li>{% endfor %}
						{% if buyer.tax_number %}<li>Adószám: {{ buyer.tax_number }}</li>{% endif %}
						{% if buyer.eu_vat_number %}<li>Közösségi adószám: {{ buyer.eu_vat_number }}</li>{% endif %}
						{% if buyer.bank_account %}<li>Bankszámla: {{ buyer.bank_account }}</li>{% endif %}
					</ul>
				</div>
				<div>
					<table>
						<tr>
							<th>Kiállítás dátuma</th>
							<td>{{ issue_date }}</td>
						</tr>
						{% if delivery_date %}<tr>
							<th>Teljesítés dátuma</th>
							<td>{{ delivery_date }}</td>
						</tr>{% endif %}
						{% if due_date %}<tr>
							<th>Fizetési határidő</th>
							<td>{{ due_date }}</td>
						</tr>{% endif %}
						{% if payment %}<tr>
							<th>Fizetési mód</th>
							<td>{{ payment }}</td>
						</tr>{% endif %}
						<tr>
							<th>Részösszeg</th>
							<td>{{ total_net }}</td>
						</tr>
						<tr>
							<th>Összesen</th>
							<td>{{ total_gross }} {{ currency }}</td>
						</tr>
					</table>
				</div>
			</div>
			<div class="inv-body">
				<table>
					<thead>
						<th>Termék</th>
						<th>Mennyiség</th>
						<th>Ár</th>
					</thead>
					<tbody>
						{% for item in items %}
						<tr>
							<td>
								<h4>{{ item.description }}</h4>
								<p>Nettó egységár: {{ item.unit_price }} · ÁFA {{ item.vat_rate }}{% if item.vat %}: {{ item.vat }}{% endif %}{% if item.gross %} · Bruttó: {{ item.gross }}{% endif %}</p>
							</td>
							<td>{{ item.quantity }} {{ item.unit or "" }}</td>
							<td>{{ item.net }}</td>
						</tr>
						{% endfor %}
					</tbody>
				</table>
			</div>
			<div class="inv-footer">
				<div>NOTES</div>
				<div>
					<table>
						<tr>
							<th>Nettó összesen</th>
							<td>{{ total_net }}</td>
						</tr>
						<tr>
							<th>ÁFA</th>
							<td>{{ total_vat }}</td>
						</tr>
						<tr>
							<th>Végösszeg</th>
							<td>{{ total_gross }} {{ currency }}</td>
						</tr>
					</table>
				</div>
			</div>
		</div>
	</body>
</html>
"""

ANVILCO = """<!DOCTYPE html>
<html lang="hu">
<head>
  <meta charset="utf-8">
  <base href="{{ base_href }}">
  <title>Számla</title>
  <link rel="stylesheet" href="./modern-normalize.css">
  <link rel="stylesheet" href="./invoice.css">
  <link rel="stylesheet" href="./invoice-pdf.css">
</head>
<body>

<table class="invoice-info-container">
  <tr>
    <td rowspan="2" class="client-name">
      {{ buyer.name }}
    </td>
    <td>
      {{ seller.name }}
    </td>
  </tr>
  <tr>
    <td>
      {{ seller.address or "" }}
    </td>
  </tr>
  <tr>
    <td>
      {% for line in buyer.address_lines %}{{ line }} {% endfor %}
      {% if buyer.tax_number %}<br>Adószám: <strong>{{ buyer.tax_number }}</strong>{% endif %}
      {% if buyer.eu_vat_number %}<br>Közösségi adószám: <strong>{{ buyer.eu_vat_number }}</strong>{% endif %}
      {% if buyer.bank_account %}<br>Bankszámla: <strong>{{ buyer.bank_account }}</strong>{% endif %}
    </td>
    <td>
      {% if seller.tax_number %}Adószám: {{ seller.tax_number }}{% endif %}
    </td>
  </tr>
  <tr>
    <td>
      {{ title }} kelte: <strong>{{ issue_date }}</strong>
      {% if delivery_date %}<br>Teljesítés: <strong>{{ delivery_date }}</strong>{% endif %}
    </td>
    <td>
      {% if seller.eu_vat_number %}Közösségi adószám: {{ seller.eu_vat_number }}{% endif %}
    </td>
  </tr>
  <tr>
    <td>
      Számlaszám: <strong>{{ invoice_number }}</strong>
    </td>
    <td>
    </td>
  </tr>
</table>


<table class="line-items-container">
  <thead>
    <tr>
      <th class="heading-quantity">Menny.</th>
      <th class="heading-description">Megnevezés</th>
      <th class="heading-price">Egységár</th>
      <th class="heading-price">ÁFA</th>
      <th class="heading-subtotal">Nettó</th>
    </tr>
  </thead>
  <tbody>
    {% for item in items %}
    <tr>
      <td>{{ item.quantity }} {{ item.unit or "" }}</td>
      <td>{{ item.description }}{% if item.gross %}<br><small>ÁFA: {{ item.vat }} · bruttó: {{ item.gross }}</small>{% endif %}</td>
      <td class="right">{{ item.unit_price }}</td>
      <td class="right">{{ item.vat_rate }}</td>
      <td class="bold">{{ item.net }}</td>
    </tr>
    {% endfor %}
  </tbody>
</table>


<table class="line-items-container has-bottom-border">
  <thead>
    <tr>
      <th>Fizetési adatok</th>
      <th>Határidő</th>
      <th>Fizetendő</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td class="payment-info">
        {% if payment %}<div>
          Fizetési mód: <strong>{{ payment }}</strong>
        </div>{% endif %}
        {% if seller.bank_account %}<div>
          Számlaszám: <strong>{{ seller.bank_account }}</strong>
        </div>{% endif %}
        <div>
          Nettó: <strong>{{ total_net }}</strong> · ÁFA: <strong>{{ total_vat }}</strong>
        </div>
      </td>
      <td class="large">{{ due_date or "" }}</td>
      <td class="large total">{{ total_gross }} {{ currency }}</td>
    </tr>
  </tbody>
</table>

<div class="footer">
  <div class="footer-info">
    NOTES
  </div>
  <div class="footer-thanks">
    <span>Köszönjük!</span>
  </div>
</div>
</body>
</html>
"""

TAHIRTAOUS = """<body>

	<div class="container">

		<div class="row">
			<div class="col-xs-6">
			  <h1>
			      {{ seller.name }}
			  </h1>
			</div>
			<div class="col-xs-6 text-right">
			  <h1>{{ title | upper }}</h1>
			  <h1><small>Sorszám: {{ invoice_number }}</small></h1>
			</div>
		</div>

		  <div class="row">
		    <div class="col-xs-5">
		      <div class="panel panel-default">
		              <div class="panel-heading">
		                <h4>Eladó: {{ seller.name }}</h4>
		              </div>
		              <div class="panel-body">
		                <p>
		                  {% for line in seller.address_lines %}{{ line }}<br>{% endfor %}
		                  SELLER_EXTRA
		                </p>
		              </div>
		            </div>
		    </div>
		    <div class="col-xs-5 col-xs-offset-2 text-right">
		      <div class="panel panel-default">
		              <div class="panel-heading">
		                <h4>Vevő: {{ buyer.name }}</h4>
		              </div>
		              <div class="panel-body">
		                <p>
		                  {% for line in buyer.address_lines %}{{ line }}<br>{% endfor %}
		                  BUYER_EXTRA
		                </p>
		              </div>
		            </div>
		    </div>
		  </div>

		         <table class="table table-bordered">
        <thead>
          <tr>
            <th><h4>Tétel</h4></th>
            <th><h4>Menny.</h4></th>
            <th><h4>Egységár</h4></th>
            <th><h4>ÁFA</h4></th>
            <th><h4>Nettó</h4></th>
            <th><h4>ÁFA összeg</h4></th>
            <th><h4>Bruttó</h4></th>
          </tr>
        </thead>
        <tbody>
          {% for item in items %}
          <tr>
            <td>{{ item.description }}</td>
            <td class="text-right">{{ item.quantity }} {{ item.unit or "" }}</td>
            <td class="text-right">{{ item.unit_price }}</td>
            <td class="text-right">{{ item.vat_rate }}</td>
            <td class="text-right">{{ item.net }}</td>
            <td class="text-right">{{ item.vat or "-" }}</td>
            <td class="text-right">{{ item.gross or "-" }}</td>
          </tr>
          {% endfor %}
        </tbody>
      </table>

		<div class="row text-right">
			<div class="col-xs-2 col-xs-offset-8">
				<p>
					<strong>
						Nettó : <br>
						ÁFA : <br>
						Összesen : <br>
					</strong>
				</p>
			</div>
			<div class="col-xs-2">
				<strong>
					{{ total_net }} {{ currency }} <br>
					{{ total_vat }} {{ currency }} <br>
					{{ total_gross }} {{ currency }} <br>
				</strong>
			</div>
		</div>


		<div class="row">
		  <div class="col-xs-5">
		    <div class="panel panel-info">
			  <div class="panel-heading">
			    <h4>Fizetés</h4>
			  </div>
			  <div class="panel-body">
			    <p>Kelt: {{ issue_date }}</p>
			    {% if delivery_date %}<p>Teljesítés: {{ delivery_date }}</p>{% endif %}
			    {% if due_date %}<p>Fizetési határidő: {{ due_date }}</p>{% endif %}
			    {% if payment %}<p>Fizetési mód: {{ payment }}</p>{% endif %}
			  </div>
			</div>
		  </div>
		  <div class="col-xs-7">
		   <div class="span7">
			  <div class="panel panel-info">
			    <div class="panel-heading">
			      <h4>Megjegyzés</h4>
			    </div>
			    <div class="panel-body">
			      <p>
			        NOTES
			      </p>
			    </div>
			  </div>
			</div>
		  </div>
		</div>

	</div>

</body>
</html>
"""


def copy_text(src: Path, dst: Path) -> None:
    """Copy a text file with LF line endings, no trailing spaces and one final newline."""
    text = src.read_text(encoding="utf-8").replace("\r\n", "\n").replace("\r", "\n")
    lines = [line.rstrip() for line in text.split("\n")]
    dst.write_text("\n".join(lines).strip("\n") + "\n", encoding="utf-8", newline="\n")


def tidy(html: str) -> str:
    lines = [line.rstrip() for line in html.replace("\r\n", "\n").split("\n")]
    return "\n".join(lines).strip("\n") + "\n"


def _head(original: str) -> str:
    """The original document up to <body>, made offline and Hungarian."""
    head = original[: original.index("<body")]
    head = re.sub(r"@import url\([^)]*\);?", "", head)
    head = re.sub(r"<link[^>]*https?://[^>]*>", "", head, flags=re.DOTALL)
    head = re.sub(r"<title>[^<]*</title>", "<title>Számla</title>", head)
    head = head.replace('lang="en"', 'lang="hu"')
    return re.sub(r"(<head>)", r'\1\n\t<base href="{{ base_href }}" />', head, count=1)


def _body(body: str) -> str:
    return (
        body.replace("SELLER_EXTRA", SELLER_EXTRA)
        .replace("BUYER_EXTRA", BUYER_EXTRA)
        .replace("NOTES", NOTES)
    )


SOURCES = {
    "sparksuite": ("sparksuite_simple-html-invoice-template", "invoice.html", SPARKSUITE, []),
    "inambe": ("Inambe_html-invoice-template", "invoice.html", INAMBE, []),
    "anvilco": (
        "anvilco_html-pdf-invoice-template",
        None,
        ANVILCO,
        ["invoice.css", "invoice-pdf.css", "web/modern-normalize.css"],
    ),
    "tahirtaous": (
        "tahirtaous_Bootstrap-invoice-Template",
        "invoice.html",
        TAHIRTAOUS,
        ["bootstrap2.css"],
    ),
}
REPOS = {
    "sparksuite": "sparksuite/simple-html-invoice-template",
    "inambe": "Inambe/html-invoice-template",
    "anvilco": "anvilco/html-pdf-invoice-template",
    "tahirtaous": "tahirtaous/Bootstrap-invoice-Template",
}
SOURCE_MD = """# {name}

- Origin: https://github.com/{repo}, commit {commit}
- License: {license} (see LICENSE in this directory)
- Changes: labels translated to Hungarian, sample values replaced by Jinja tags, remote logo
  and fonts removed; values the layout has no column for share a cell
  (scripts/adapt_html_templates.py). Markup and stylesheet are the template's own.
"""


def main(downloads: Path, out_dir: Path, commits: dict[str, str]) -> None:
    for name, (repo_dir, html_name, body, assets) in SOURCES.items():
        src = downloads / repo_dir
        target = out_dir / name
        target.mkdir(parents=True, exist_ok=True)
        if html_name is None:
            html = _body(body)
        else:
            original = (src / html_name).read_text(encoding="utf-8")
            html = _head(original) + _body(body)
        (target / "template.html").write_text(tidy(html), encoding="utf-8", newline="\n")
        for asset in assets:
            copy_text(src / asset, target / Path(asset).name)
        copy_text(src / "LICENSE", target / "LICENSE")
        license_text = (src / "LICENSE").read_text(encoding="utf-8")
        license_id = "Unlicense" if "unlicense" in license_text.lower() else "MIT"
        (target / "SOURCE.md").write_text(
            SOURCE_MD.format(name=name, repo=REPOS[name], commit=commits[name], license=license_id),
            encoding="utf-8",
            newline="\n",
        )
        print(f"{target}: ok")


if __name__ == "__main__":
    pairs = dict(arg.split("=", 1) for arg in sys.argv[3:])
    main(Path(sys.argv[1]), Path(sys.argv[2]), pairs)

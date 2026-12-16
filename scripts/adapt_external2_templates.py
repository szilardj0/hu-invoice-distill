"""Turn the accepted external-set-2 templates into test-set templates (templates_external2/).

Selection and reasons: templates_external2/README.md. The sources are shallow clones in
.cache/external2_downloads/<owner>__<repo>/ (untrusted data: this script only reads them).

HTML: the original <head> is kept (remote fonts and scripts removed, the Bootstrap 3.3.7
stylesheet linked from a local copy, <base href> added); the body markup and classes are the
template's own, with labels translated to Hungarian and sample values replaced by Jinja tags of
the shared context (templates_external/README.md). Screen-only tooling (edit bars, settings
forms, demo notices, scripts) is dropped. Kimai's Twig is rewritten as Jinja by hand. Values a
layout has no place for share a cell, as a user of that template would do.

DOCX (python-docx): `${...}` placeholders and English or German labels are replaced; party,
payment and note blocks become docxtpl paragraphs, the item row a docxtpl row loop.

XLSX (openpyxl): placeholders, labels and formulas become Jinja cells; the sheet is fitted to
one page wide.

Usage: uv run python -I scripts/adapt_external2_templates.py .cache/external2_downloads templates_external2
"""

import copy
import re
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from docx import Document
from lxml import etree
from openpyxl import load_workbook
from openpyxl.styles import Alignment

sys.path.insert(0, str(Path(__file__).resolve().parent))
from adapt_office_templates import (
    XML_SPACE,
    Line,
    notes_block,
    optional,
    parts,
    party,
    replace_paragraphs,
    w,
)

BOOTSTRAP_DIR = "twbs__bootstrap-v3.3.7"
BOOTSTRAP_LINK = '<link rel="stylesheet" href="bootstrap.min.css">'

# ---------------------------------------------------------------- shared HTML snippets


def ids(p: str, sep: str = "<br>", bank: bool = True) -> str:
    keys = [("tax_number", "Adószám"), ("eu_vat_number", "Közösségi adószám")]
    if bank:
        keys.append(("bank_account", "Bankszámla"))
    return "".join(
        f"{{% if {p}.{k} %}}{label}: {{{{ {p}.{k} }}}}{sep}{{% endif %}}" for k, label in keys
    )


def lines(p: str, sep: str = "<br>") -> str:
    return f"{{% for line in {p}.address_lines %}}{{{{ line }}}}{sep}{{% endfor %}}"


ITEM_VAT = (
    "ÁFA {{ item.vat_rate }}{% if item.vat %}: {{ item.vat }}{% endif %}"
    "{% if item.gross %} · bruttó: {{ item.gross }}{% endif %}"
)

# ---------------------------------------------------------------- HTML bodies

NIRAJ1 = f"""<body>
	<section class="back">
		<div class="container">
			<div class="row">
				<div class="col-xs-12">
					<div class="invoice-wrapper">
						<div class="invoice-top">
							<div class="row">
								<div class="col-sm-6">
									<div class="invoice-top-left">
										<h2 class="client-company-name">{{{{ buyer.name }}}}</h2>
										<h6 class="client-address">{lines("buyer")}{ids("buyer")}</h6>
										<h4>Teljesítés és fizetés</h4>
										<h5>{{% if delivery_date %}}Teljesítés: {{{{ delivery_date }}}}<br>{{% endif %}}{{% if due_date %}}Fizetési határidő: {{{{ due_date }}}}<br>{{% endif %}}{{% if payment %}}Fizetési mód: {{{{ payment }}}}<br>{{% endif %}}Pénznem: {{{{ currency }}}}</h5>
									</div>
								</div>
								<div class="col-sm-6">
									<div class="invoice-top-right">
										<h2 class="our-company-name">{{{{ seller.name }}}}</h2>
										<h6 class="our-address">{lines("seller")}{{% if seller.eu_vat_number %}}Közösségi adószám: {{{{ seller.eu_vat_number }}}}{{% endif %}}</h6>
										<h5>Kelt: {{{{ issue_date }}}}</h5>
									</div>
								</div>
							</div>
						</div>
						<div class="invoice-bottom">
							<div class="row">
								<div class="col-xs-12">
									<h2 class="title">{{{{ title }}}}</h2>
								</div>
								<div class="clearfix"></div>

								<div class="col-sm-3 col-md-3">
									<div class="invoice-bottom-left">
										<h5>Számlaszám</h5>
										<h4>{{{{ invoice_number }}}}</h4>
									</div>
								</div>
								<div class="col-md-offset-1 col-md-8 col-sm-9">
									<div class="invoice-bottom-right">
										<table class="table">
											<thead>
												<tr>
													<th>Menny.</th>
													<th>Megnevezés</th>
													<th>Ár</th>
												</tr>
											</thead>
											<tbody>
												{{% for item in items %}}
												<tr class="line-row">
													<td><span class="qty">{{{{ item.quantity }}}} {{{{ item.unit or "" }}}}</span></td>
													<td><span class="desc">{{{{ item.description }}}}<br>Egységár: {{{{ item.unit_price }}}} · {ITEM_VAT}</span></td>
													<td><span class="price">{{{{ item.net }}}}</span></td>
												</tr>
												{{% endfor %}}
												<tr class="spacer-row"></tr>
											</tbody>
											<thead class="totals">
												<tr>
													<th>Nettó összesen</th>
													<th></th>
													<th>{{{{ total_net }}}}</th>
												</tr>
												<tr>
													<th>ÁFA</th>
													<th></th>
													<th>{{{{ total_vat }}}}</th>
												</tr>
												<tr>
													<th>Összesen</th>
													<th></th>
													<th>{{{{ total_gross }}}} {{{{ currency }}}}</th>
												</tr>
											</thead>
										</table>
										{{% if notes %}}
										<h4 class="terms">Megjegyzések</h4>
										<ul>
											{{% for n in notes %}}<li>{{{{ n }}}}</li>{{% endfor %}}
										</ul>
										{{% endif %}}
									</div>
								</div>
								<div class="clearfix"></div>
								<div class="col-xs-12">
									<hr class="divider">
								</div>
								<div class="col-sm-4">
									<h6 class="text-left">{{{{ seller.name }}}}</h6>
								</div>
								<div class="col-sm-4">
									<h6 class="text-center">{{% if seller.tax_number %}}Adószám: {{{{ seller.tax_number }}}}{{% endif %}}</h6>
								</div>
								<div class="col-sm-4">
									<h6 class="text-right">{{% if seller.bank_account %}}Bankszámla: {{{{ seller.bank_account }}}}{{% endif %}}</h6>
								</div>
							</div>
							<div class="bottom-bar"></div>
						</div>
					</div>
				</div>
			</div>
		</div>
	</section>
</body>
</html>
"""

NIRAJ2 = f"""<body>
	<section class="back">
		<div class="container">
			<div class="row">
				<div class="col-xs-12">
					<div class="invoice-wrapper">
						<div class="invoice-top">
							<div class="row">
								<div class="col-sm-6">
									<div class="invoice-top-left">
										<h2>{{{{ seller.name }}}}</h2>
										<h3>{{{{ seller.address or "" }}}}</h3>
										<h5>{ids("seller", bank=False)}</h5>

										<h4>{{{{ title }}}}</h4>
										<h6>Számlaszám: {{{{ invoice_number }}}}<br>Kelt: {{{{ issue_date }}}}{{% if delivery_date %}}<br>Teljesítés: {{{{ delivery_date }}}}{{% endif %}}{{% if due_date %}}<br>Fizetési határidő: {{{{ due_date }}}}{{% endif %}}{{% if payment %}}<br>Fizetési mód: {{{{ payment }}}}{{% endif %}}</h6>
									</div>
								</div>
								<div class="col-sm-6">
									<div class="invoice-top-right">
										<h2>{{{{ buyer.name }}}}</h2>
										<h3>{{{{ buyer.address or "" }}}}</h3>
										<h5>{ids("buyer")}</h5>
									</div>
								</div>
							</div>
						</div>
						<div class="invoice-bottom">
							<div class="row">
								<div class="col-xs-12">
									<div class="task-table-wrapper">
										<table class="table">
											<thead>
												<tr>
													<th class="uc">Megnevezés</th>
													<th class="uc">Egységár</th>
													<th class="uc">Mennyiség</th>
													<th class="uc">Nettó</th>
												</tr>
											</thead>
											<tbody>
												{{% for item in items %}}
												<tr class="line-row">
													<td class="desc">
														<h3>{{{{ item.description }}}}</h3>
														<h5>{ITEM_VAT}</h5>
													</td>
													<td><h4 class="rate">{{{{ item.unit_price }}}}</h4></td>
													<td><h4 class="hours">{{{{ item.quantity }}}} {{{{ item.unit or "" }}}}</h4></td>
													<td><h4 class="amount">{{{{ item.net }}}}</h4></td>
												</tr>
												{{% endfor %}}
											</tbody>
										</table>
									</div>
								</div>
								<div class="clearfix"></div>
								<div class="col-md-12">
									<div class="invoice-bottom-total">
										<div class="col-sm-8 no-padding">
											<div class="sub-total-box">
												<h6 class="uc">Nettó</h6>
												<h5>{{{{ total_net }}}}</h5>
											</div>
											<div class="add-box">
												<h3>+</h3>
											</div>
											<div class="tax-box">
												<h6 class="uc">ÁFA</h6>
												<h5>{{{{ total_vat }}}}</h5>
											</div>
										</div>
										<div class="col-sm-4 no-padding">
											<div class="total-box">
												<h6 class="uc">Fizetendő</h6>
												<h3>{{{{ total_gross }}}} {{{{ currency }}}}</h3>
											</div>
										</div>
									</div>
								</div>
								<div class="clearfix"></div>
								{{% if notes %}}
								<div class="col-xs-12">
									<p>{{% for n in notes %}}{{{{ n }}}}<br>{{% endfor %}}</p>
								</div>
								{{% endif %}}
								<div class="col-xs-12">
									<hr class="divider">
								</div>
								<div class="col-sm-4">
									<h6 class="text-left">{{{{ seller.name }}}}</h6>
								</div>
								<div class="col-sm-4">
									<h6 class="text-center">{{% if seller.bank_account %}}Bankszámla: {{{{ seller.bank_account }}}}{{% endif %}}</h6>
								</div>
								<div class="col-sm-4">
									<h6 class="text-right">Pénznem: {{{{ currency }}}}</h6>
								</div>
							</div>
							<div class="bottom-bar"></div>
						</div>
					</div>
				</div>
			</div>
		</div>
	</section>
</body>
</html>
"""

NIRAJ3 = f"""<body>
	<section class="invoice">
		<div class="bg-color"></div>
		<div class="container">
			<div class="row">
				<div class="col-xs-12">
					<div class="invoice-wrapper">
						<div class="invoice-top">
							<div class="row">
								<div class="col-sm-6">
									<div class="invoice-top-left">
										<h1>{{{{ seller.name }}}}</h1>
										<h5>{{{{ seller.address or "" }}}}</h5>
									</div>
								</div>
								<div class="col-sm-6">
									<div class="invoice-top-right">
										<h4 class="uc">{{{{ title }}}}</h4>
										<h6>#{{{{ invoice_number }}}}</h6>
										<h3>Kelt: {{{{ issue_date }}}}</h3>
										<h2 class="amount">{{{{ total_gross }}}} {{{{ currency }}}}</h2>
									</div>
								</div>
							</div>
						</div>
						<div class="invoice-bottom">
							{{% for item in items %}}
							<div class="service-row">
								<div class="row">
									<div class="col-sm-8">
										<h2 class="service-title">{{{{ item.description }}}}</h2>
										<h5 class="service-subtitle">{{{{ item.quantity }}}} {{{{ item.unit or "" }}}} × {{{{ item.unit_price }}}} · {ITEM_VAT}</h5>
									</div>
									<div class="col-sm-4">
										<h3 class="service-price">{{{{ item.net }}}}</h3>
										{{% if item.gross %}}<h6 class="price-info">Bruttó: {{{{ item.gross }}}}</h6>{{% endif %}}
									</div>
								</div>
								<hr>
							</div>
							{{% endfor %}}

							<div class="row">
								<div class="col-sm-9 col-xs-8">
									<h4 class="sub-total uc">Nettó összesen</h4>
								</div>
								<div class="col-sm-3 col-xs-4">
									<h3 class="sub-total-price">{{{{ total_net }}}}</h3>
								</div>
								<div class="clearfix"></div>
								<div class="col-sm-9 col-xs-8">
									<h4 class="discount uc">ÁFA</h4>
								</div>
								<div class="col-sm-3 col-xs-4">
									<h3 class="discount-price">{{{{ total_vat }}}}</h3>
								</div>
								<div class="clearfix"></div>
								<div class="col-sm-9 col-xs-8">
									<h3 class="total-due uc">Fizetendő</h3>
								</div>
								<div class="col-sm-3 col-xs-4">
									<h3 class="total-due-price">{{{{ total_gross }}}} {{{{ currency }}}}</h3>
								</div>
							</div>
						</div>
						<div class="footer">
							<div class="row">
								<div class="col-md-3">
									<div class="client-address">
										<h6 class="uc">Vevő</h6>
										<h2>{{{{ buyer.name }}}}</h2>
										<h4>
											{lines("buyer")}{ids("buyer")}
										</h4>
									</div>
								</div>
								<div class="col-md-3">
									<div class="our-address">
										<h6 class="uc">Eladó</h6>
										<h2>{{{{ seller.name }}}}</h2>
										<h4>
											{lines("seller")}{ids("seller")}
										</h4>
									</div>
								</div>
								<div class="col-md-offset-1 col-md-5">
									<div class="note">
										<h6 class="uc">Megjegyzés</h6>
										<p>{{% if delivery_date %}}Teljesítés: {{{{ delivery_date }}}}<br>{{% endif %}}{{% if due_date %}}Fizetési határidő: {{{{ due_date }}}}<br>{{% endif %}}{{% if payment %}}Fizetési mód: {{{{ payment }}}}<br>{{% endif %}}{{% for n in notes %}}{{{{ n }}}}<br>{{% endfor %}}</p>
									</div>
								</div>
							</div>
						</div>
					</div>
				</div>
			</div>
		</div>
	</section>
</body>
</html>
"""

BARBOSA = f"""<body>
    <div id="app" class="container invoice page">
        <div class="row row-equal">
            <!-- data -->
            <div class="col-xs-4 data py-4 col-equal">
                <div class="spacer-lg">&nbsp;</div>
                <div class="line mb-4"></div>
                <h1>{{{{ title|upper }}}}</h1>

                <div class="data-box">
                    <div class="data-separator d-block"></div>
                    <h4 class="text-muted font-weight-light">SORSZÁM</h4>
                    <h4 class="font-weight-bold">{{{{ invoice_number }}}}</h4>
                </div>
                <div class="data-box">
                    <div class="data-separator d-block"></div>
                    <h4 class="text-muted font-weight-light">KELT</h4>
                    <h4 class="font-weight-bold">{{{{ issue_date }}}}</h4>
                </div>
                {{% if delivery_date %}}
                <div class="data-box">
                    <div class="data-separator d-block"></div>
                    <h4 class="text-muted font-weight-light">TELJESÍTÉS</h4>
                    <h4 class="font-weight-bold">{{{{ delivery_date }}}}</h4>
                </div>
                {{% endif %}}
                {{% if due_date %}}
                <div class="data-box">
                    <div class="data-separator d-block"></div>
                    <h4 class="text-muted font-weight-light">FIZETÉSI HATÁRIDŐ</h4>
                    <h4 class="font-weight-bold">{{{{ due_date }}}}</h4>
                </div>
                {{% endif %}}
                <div class="data-box">
                    <h5 class="font-weight-bold">FIZETÉSI FELTÉTELEK</h5>
                    <p>{{% if payment %}}Fizetési mód: {{{{ payment }}}}<br>{{% endif %}}Pénznem: {{{{ currency }}}}</p>
                </div>
                {{% if seller.bank_account %}}
                <div class="data-box">
                    <h5 class="font-weight-bold">UTALÁSI ADATOK</h5>
                    <h6 class="font-weight-light">BANKSZÁMLASZÁM</h6>
                    <p>{{{{ seller.bank_account }}}}</p>
                </div>
                {{% endif %}}
                <div class="data-box align-text-bottom">
                    <h1 class="font-weight-bold text-center">{{{{ seller.name }}}}</h1>
                </div>
            </div>
            <!-- end data -->

            <!-- content -->
            <div class="col-xs-8 content py-4 col-equal">
                <div class="spacer-lg">&nbsp;</div>
                <div class="line mb-4"></div>
                <!-- header -->
                <div class="header">
                    <div class="row">
                        <div class="col-xs-6 from">
                            <span class="d-block font-weight-light">ELADÓ:</span>
                            <h3>{{{{ seller.name }}}}</h3>
                            {{% for line in seller.address_lines %}}<span class="d-block font-weight-light">{{{{ line }}}}</span>{{% endfor %}}
                            {{% if seller.tax_number %}}<span class="d-block font-weight-light">Adószám: {{{{ seller.tax_number }}}}</span>{{% endif %}}
                            {{% if seller.eu_vat_number %}}<span class="d-block font-weight-light">Közösségi adószám: {{{{ seller.eu_vat_number }}}}</span>{{% endif %}}
                        </div>
                        <div class="col-xs-6 to">
                            <span class="d-block font-weight-light">VEVŐ:</span>
                            <h3>{{{{ buyer.name }}}}</h3>
                            {{% for line in buyer.address_lines %}}<span class="d-block font-weight-light">{{{{ line }}}}</span>{{% endfor %}}
                            {{% if buyer.tax_number %}}<span class="d-block font-weight-light">Adószám: {{{{ buyer.tax_number }}}}</span>{{% endif %}}
                            {{% if buyer.eu_vat_number %}}<span class="d-block font-weight-light">Közösségi adószám: {{{{ buyer.eu_vat_number }}}}</span>{{% endif %}}
                            {{% if buyer.bank_account %}}<span class="d-block font-weight-light">Bankszámla: {{{{ buyer.bank_account }}}}</span>{{% endif %}}
                        </div>
                    </div>
                </div>
                <!-- end header -->

                {{% if notes %}}
                <!-- note -->
                <div class="row mt-4">
                    <div class="col-xs-12">
                        <p class="text-justify">{{% for n in notes %}}{{{{ n }}}}<br>{{% endfor %}}</p>
                    </div>
                </div>
                <!-- end note -->
                {{% endif %}}

                <!-- items-header -->
                <div class="items-header">
                    <div class="row mt-4 items-header font-weight-bold">
                        <div class="col-xs-12 mx-2">
                            <div class="line"></div>
                        </div>
                        <div class="col-xs-6">MEGNEVEZÉS</div>
                        <div class="col-xs-2 text-center">EGYSÉGÁR</div>
                        <div class="col-xs-2 text-center">MENNY.</div>
                        <div class="col-xs-2 text-right">NETTÓ</div>
                        <div class="col-xs-12 mx-2">
                            <div class="line"></div>
                        </div>
                    </div>
                </div>
                <!-- end items-header -->

                <!-- items -->
                <div class="items">
                    {{% for item in items %}}
                    <div class="row mt-2 list-content">
                        <div class="col-xs-6">
                            <p class="without-margin">{{{{ item.description }}}}</p>
                            <p class="without-margin text-muted">
                                <small>{ITEM_VAT}</small>
                            </p>
                        </div>
                        <div class="col-xs-2 text-center">{{{{ item.unit_price }}}}</div>
                        <div class="col-xs-2 text-center">{{{{ item.quantity }}}} {{{{ item.unit or "" }}}}</div>
                        <div class="col-xs-2 text-right">{{{{ item.net }}}}</div>
                    </div>
                    {{% if not loop.last %}}
                    <div class="row">
                        <div class="col-xs-12 mx-2">
                            <div class="line-light"></div>
                        </div>
                    </div>
                    {{% endif %}}
                    {{% endfor %}}
                </div>
                <!-- end items -->

                <!-- values -->
                <div class="values">
                    <div class="row">
                        <div class="col-xs-12 mx-2">
                            <div class="line"></div>
                        </div>
                    </div>
                    <div class="row mt-2 list-content">
                        <div class="col-xs-10 font-weight-bold">
                            NETTÓ ÖSSZESEN
                        </div>
                        <div class="col-xs-2 text-right font-weight-bold">{{{{ total_net }}}}</div>
                    </div>
                    <div class="row mt-2 list-content">
                        <div class="col-xs-10">
                            ÁFA
                        </div>
                        <div class="col-xs-2 text-right">{{{{ total_vat }}}}</div>
                        <div class="col-xs-12 mx-2">
                            <div class="line-end"></div>
                        </div>
                    </div>
                    <div class="row mt-2 list-content">
                        <div class="col-xs-9">
                            <h3 class="font-weight-bold">FIZETENDŐ</h3>
                        </div>
                        <div class="col-xs-3 text-right">
                            <h3 class="font-weight-bold">{{{{ total_gross }}}} {{{{ currency }}}}</h3>
                        </div>
                    </div>
                </div>
                <!-- end values -->

                <!-- signature -->
                <div class="signature my-4">
                    <div class="row">
                        <div class="col-xs-12 text-right">
                            <h4 class="font-weight-bold">{{{{ seller.name }}}}</h4>
                            <span class="d-block font-weight-light">kiállító</span>
                        </div>
                    </div>
                </div>
                <!-- end signature -->

                <!-- gratitude -->
                <div class="gratitude text-center my-4">
                    <p class="text-muted">Ha kérdése van a számlával kapcsolatban, forduljon hozzánk bizalommal.</p>
                    <h3>Köszönjük!</h3>
                </div>
                <!-- end gratitude -->
            </div>
            <!-- end content -->
        </div>
    </div>
</body>

</html>
"""

FLOWPAYROLL = f"""<body>
  <header>
    <div>
      <h1>{{{{ title }}}}</h1>
      <div class="muted">{{{{ seller.name }}}}</div>
    </div>
    <div class="meta">
      <div><strong>{{{{ invoice_number }}}}</strong></div>
      <div class="muted">Kelt: {{{{ issue_date }}}}</div>
      {{% if delivery_date %}}<div class="muted">Teljesítés: {{{{ delivery_date }}}}</div>{{% endif %}}
      {{% if due_date %}}<div class="muted">Fizetési határidő: {{{{ due_date }}}}</div>{{% endif %}}
    </div>
  </header>

  <div class="cols">
    <div>
      <div class="muted">Szolgáltató</div>
      {{{{ seller.name }}}}<br />
      {lines("seller", "<br />")}{ids("seller", "<br />", bank=False)}
    </div>
    <div>
      <div class="muted">Vevő</div>
      {{{{ buyer.name }}}}<br />
      {lines("buyer", "<br />")}{ids("buyer", "<br />")}
    </div>
  </div>

  <table>
    <thead>
      <tr><th>Megnevezés</th><th class="num">Menny.</th><th class="num">Egységár</th><th class="num">Összeg</th></tr>
    </thead>
    <tbody>
      {{% for item in items %}}
      <tr><td>{{{{ item.description }}}}<br /><span class="muted">{ITEM_VAT}</span></td><td class="num">{{{{ item.quantity }}}} {{{{ item.unit or "" }}}}</td><td class="num">{{{{ item.unit_price }}}}</td><td class="num">{{{{ item.net }}}}</td></tr>
      {{% endfor %}}
    </tbody>
  </table>

  <table class="totals">
    <tr><td>Nettó összesen</td><td class="num">{{{{ total_net }}}}</td></tr>
    <tr><td>ÁFA</td><td class="num">{{{{ total_vat }}}}</td></tr>
    <tr class="grand"><td>Fizetendő</td><td class="num">{{{{ total_gross }}}} {{{{ currency }}}}</td></tr>
  </table>

  <div class="pay">
    <strong>Fizetési adatok</strong>
    {{% if seller.bank_account %}}<p><strong>Bankszámla:</strong> {{{{ seller.bank_account }}}}</p>{{% endif %}}
    {{% if payment %}}<p><strong>Fizetési mód:</strong> {{{{ payment }}}}</p>{{% endif %}}
  </div>

  {{% if notes %}}<p class="muted">{{% for n in notes %}}{{{{ n }}}}<br />{{% endfor %}}</p>{{% endif %}}

  <footer>
    {{{{ seller.name }}}}{{% if seller.address %}} · {{{{ seller.address }}}}{{% endif %}}
  </footer>
</body>
</html>
"""

VINAY = f"""<body>
        <div id="invoice_pane">
            <center>
            <br>
            <table width="650" border="0" cellspacing="0" cellpadding="0">
                <tr>
                    <td align="left" valign="top" width="55%">
                        <span id="customer_details">
                            <i><small>Vevő</small></i><br>
                            <big><b>{{{{ buyer.name }}}}</b></big><br>
                            {lines("buyer")}
                            {ids("buyer")}
                        </span>
                    </td>
                    <td align="right">
                        <b><big>{{{{ seller.name }}}}</big></b><br>
                        {lines("seller")}
                        {ids("seller")}
                    </td>
                </tr>
            </table>
            <hr>
            <table width="650" border="0" cellspacing="0" cellpadding="0">
                <tr>
                    <td align="left">
                        <b>{{{{ title }}}}</b>
                    </td>
                    <td align="right" valign="top">
                        Kelt: {{{{ issue_date }}}}<br>
                        {{% if delivery_date %}}Teljesítés: {{{{ delivery_date }}}}<br>{{% endif %}}
                        {{% if due_date %}}Fizetési határidő: {{{{ due_date }}}}<br>{{% endif %}}
                        <b>Számlaszám: {{{{ invoice_number }}}}</b>
                    </td>
                </tr>
            </table>
            <table width="650" border="1" cellspacing="0" cellpadding="0">
                <td valign="top" align="left" width="65%">
                    <table border="1" width="100%" cellspacing="0" cellpadding="0">
                        <tbody>
                            <tr align="center">
                                <th>Ssz.</th>
                                <th>Megnevezés</th>
                                <th>Egységár</th>
                                <th>Menny.</th>
                                <th>Nettó</th>
                            </tr>
                            {{% for item in items %}}
                            <tr>
                                <td align="center">{{{{ item.no }}}}</td>
                                <td>{{{{ item.description }}}}<br><small>{ITEM_VAT}</small></td>
                                <td align="right">{{{{ item.unit_price }}}}</td>
                                <td align="right">{{{{ item.quantity }}}} {{{{ item.unit or "" }}}}</td>
                                <td align="right">{{{{ item.net }}}}</td>
                            </tr>
                            {{% endfor %}}
                        </tbody>
                    </table>
                </td>
                <td align="center">
                    <table width="85%" border="0" cellspacing="0" cellpadding="0">
                        {{% if payment %}}
                        <tr>
                            <td align="left" width="50%"><b>Fizetési mód</b></td>
                            <td align="left" width="5%">:</td>
                            <td align="left"><b>{{{{ payment }}}}</b></td>
                        </tr>
                        <tr><td colspan="3">&nbsp;</td></tr>
                        {{% endif %}}
                        <tr>
                            <td align="left" width="50%"><b>Nettó összesen</b>(+)</td>
                            <td align="left" width="5%">:</td>
                            <td align="left"><b>{{{{ total_net }}}}</b></td>
                        </tr>
                        <tr>
                            <td align="left">ÁFA(+)</td>
                            <td align="left">:</td>
                            <td align="left">{{{{ total_vat }}}}</td>
                        </tr>
                        <tr><td colspan="3">&nbsp;</td></tr>
                        <tr>
                            <td align="left"><b>FIZETENDŐ</b>(=)</td>
                            <td align="left">:</td>
                            <td align="left"><b><big>{{{{ total_gross }}}} {{{{ currency }}}}</big></b></td>
                        </tr>
                    </table>
                </td>
            </table>
            <br>
            <span>{{% for n in notes %}}{{{{ n }}}}<br>{{% endfor %}}</span><br>
            </center>
        </div>
    </body>
</html>
"""

# The Kimai DIN 5008 template, rewritten as Jinja. Its mPDF page header and footer (inside an
# HTML comment, so a browser never shows them) are ordinary fixed elements here, and the page
# margins of mPDF become a zero-margin page with a repeating table header/footer as spacer.
DIN5008 = f"""<!DOCTYPE html>
<html lang="hu">
<head>
    <base href="{{{{ base_href }}}}" />
    <meta charset="UTF-8">
    <title>Számla</title>
    <style>
        @page {{
            size: A4;
            margin: 0;
        }}

        body {{
            font-family: 'Arial', sans-serif;
            font-size: 10pt;
            line-height: 14pt;
            margin: 0;
            padding: 0;
            -webkit-print-color-adjust: exact;
            print-color-adjust: exact;
        }}

        .header {{
            position: fixed;
            top: 0;
            left: 0;
            width: 100%;
            height: 25mm;
            padding-top: 5mm;
            font-weight: bold;
            background: #708090;
            border: none;
            box-shadow: 0 0 10mm #000;
        }}

        .header-company {{
            font-size: 20pt;
            font-weight: bold;
            text-align: center;
            vertical-align: middle;
            padding-right: 20mm;
            height: 20mm;
            color: #fff;
        }}

        .page-frame {{
            width: 100%;
            border-collapse: collapse;
        }}

        .page-frame > thead td {{
            height: 45mm;
            padding: 0;
        }}

        .page-frame > tfoot td {{
            height: 32mm;
            padding: 0;
        }}

        .page-frame > tbody > tr > td {{
            padding: 0 20mm 0 25mm;
        }}

        .invoice-head {{
            display: flex;
            justify-content: space-between;
            min-height: 45mm;
        }}

        .invoice-address {{
            display: block;
            overflow: visible;
            width: 85mm;
            padding: 0;
        }}

        address {{
            font-style: normal;
        }}

        .address-sender td {{
            height: 17.7mm;
            font-size: 8pt;
            vertical-align: bottom;
            border-bottom: 1px dotted #000;
        }}

        .address-recipient {{
            padding-top: 1mm;
        }}

        .invoice-details {{
            overflow: visible;
            width: 75mm;
            margin-top: 5mm;
        }}

        .invoice-details-label {{
            text-align: right;
            font-weight: normal;
        }}

        .invoice-details-value {{
            padding-left: 2mm;
        }}

        .content {{
            margin-top: 14pt;
        }}

        .items th {{
            color: #708090;
            border-bottom: 1px solid #000;
        }}

        .items th,
        .items td {{
            padding: 1mm 0.5mm;
        }}

        .text-nowrap {{
            white-space: nowrap;
        }}

        .text-left {{
            text-align: left;
        }}

        .text-right {{
            text-align: right;
        }}

        .text-small,
        small {{
            font-size: 8pt;
        }}

        .footer-wrap {{
            position: fixed;
            left: 25mm;
            right: 20mm;
            bottom: 8mm;
        }}

        .footer {{
            padding-top: 5mm;
            font-size: 8pt;
            border-top: 1px solid #708090;
        }}

        .footer td {{
            padding: 0 3mm;
            vertical-align: top;
        }}

        .fold_mark {{
            position: fixed;
            left: 0;
            top: 105mm;
            width: 5mm;
            border-bottom: 1px solid #cccccc;
        }}

        .fold_mark_1 {{
            top: 105mm;
        }}

        .fold_mark_2 {{
            top: 210mm;
        }}

        .hole_mark {{
            position: fixed;
            left: 0;
            top: 148.5mm;
            width: 10mm;
            border-bottom: 2px solid #cccccc;
        }}
    </style>
</head>
<body>
<div class="header">
    <table cellpadding="0" cellspacing="0" width="100%" border="0">
        <tr>
            <td class="header-company">
                {{{{ seller.name }}}}
            </td>
        </tr>
    </table>
</div>
<div class="fold_mark fold_mark_1"></div>
<div class="hole_mark"></div>
<div class="fold_mark fold_mark_2"></div>
<div class="footer-wrap">
    <table class="footer" cellpadding="0" cellspacing="0" width="100%" border="0">
        <tr>
            <td style="width: 28%">
                {{{{ seller.name }}}}<br>
                {lines("seller")}
            </td>
            <td>
                {ids("seller", bank=False)}
            </td>
            <td width="33%">
                {{% if seller.bank_account %}}Bankszámla: {{{{ seller.bank_account }}}}{{% endif %}}
            </td>
        </tr>
    </table>
</div>
<table class="page-frame">
<thead><tr><td></td></tr></thead>
<tfoot><tr><td></td></tr></tfoot>
<tbody><tr><td>
    <div class="invoice-head">
        <div class="invoice-address">
            <address class="address-sender">
                <table cellpadding="0" cellspacing="0" width="100%" border="0">
                    <tr>
                        <td>{{{{ seller.name }}}}{{% if seller.address %}} &bull; {{{{ seller.address }}}}{{% endif %}}</td>
                    </tr>
                </table>
            </address>

            <address class="address-recipient">
                {{{{ buyer.name }}}}<br>
                {lines("buyer")}
                {{% if buyer.bank_account %}}Bankszámla: {{{{ buyer.bank_account }}}}{{% endif %}}
            </address>
        </div>

        <div class="invoice-details">
            <table cellpadding="0" cellspacing="0" width="100%" border="0">
                <tr>
                    <th class="invoice-details-label">Számlaszám:</th>
                    <td class="invoice-details-value">{{{{ invoice_number }}}}</td>
                </tr>
                {{% if delivery_date %}}
                <tr>
                    <th class="invoice-details-label">Teljesítés:</th>
                    <td class="invoice-details-value">{{{{ delivery_date }}}}</td>
                </tr>
                {{% endif %}}
                {{% if due_date %}}
                <tr>
                    <td class="invoice-details-label">Fizetési határidő:</td>
                    <td class="invoice-details-value">{{{{ due_date }}}}</td>
                </tr>
                {{% endif %}}
                {{% if buyer.tax_number %}}
                <tr>
                    <th class="invoice-details-label">Vevő adószáma:</th>
                    <td class="invoice-details-value">{{{{ buyer.tax_number }}}}</td>
                </tr>
                {{% endif %}}
                {{% if buyer.eu_vat_number %}}
                <tr>
                    <th class="invoice-details-label">Vevő közösségi adószáma:</th>
                    <td class="invoice-details-value">{{{{ buyer.eu_vat_number }}}}</td>
                </tr>
                {{% endif %}}
                <tr>
                    <td colspan="2">&nbsp;</td>
                </tr>
                {{% if payment %}}
                <tr>
                    <th class="invoice-details-label">Fizetési mód:</th>
                    <td class="invoice-details-value">{{{{ payment }}}}</td>
                </tr>
                {{% endif %}}
                <tr>
                    <th class="invoice-details-label">Pénznem:</th>
                    <td class="invoice-details-value">{{{{ currency }}}}</td>
                </tr>
                <tr>
                    <td colspan="2">&nbsp;</td>
                </tr>
                <tr>
                    <td class="invoice-details-label">Kelt:</td>
                    <td class="invoice-details-value">{{{{ issue_date }}}}</td>
                </tr>
            </table>
        </div>
    </div>

    <div class="content">
        <div class="subject">
            <h1>{{{{ title }}}}</h1>
        </div>

        <div class="items">
            <table cellpadding="0" cellspacing="0" width="100%" border="0">
                <thead>
                <tr>
                    <th class="text-left">Ssz.</th>
                    <th class="text-left">Megnevezés</th>
                    <th class="text-right text-nowrap">Egységár</th>
                    <th class="text-right text-nowrap">Mennyiség</th>
                    <th class="text-right text-nowrap">Nettó ár</th>
                </tr>
                </thead>
                <tbody>
                {{% for item in items %}}
                    <tr>
                        <td class="text-left">{{{{ item.no }}}}</td>
                        <td class="text-left">
                            <strong>{{{{ item.description }}}}</strong>
                            <br><small>{ITEM_VAT}</small>
                        </td>
                        <td class="text-right text-nowrap">{{{{ item.unit_price }}}}</td>
                        <td class="text-right text-nowrap">{{{{ item.quantity }}}} {{{{ item.unit or "" }}}}</td>
                        <td class="text-right text-nowrap">{{{{ item.net }}}}</td>
                    </tr>
                {{% endfor %}}
                </tbody>
                <tfoot>
                    <tr>
                        <td colspan="4" class="text-right text-nowrap">
                            Nettó összesen
                        </td>
                        <td class="text-right text-nowrap">{{{{ total_net }}}} {{{{ currency }}}}</td>
                    </tr>
                    <tr>
                        <td colspan="4" class="text-right text-nowrap">
                            ÁFA
                        </td>
                        <td class="text-right text-nowrap">{{{{ total_vat }}}} {{{{ currency }}}}</td>
                    </tr>
                    <tr>
                        <td colspan="4" class="text-right text-nowrap">
                            <strong>Végösszeg</strong>
                        </td>
                        <td class="text-right text-nowrap">
                            <strong>{{{{ total_gross }}}} {{{{ currency }}}}</strong>
                        </td>
                    </tr>
                </tfoot>
            </table>
        </div>

        {{% for n in notes %}}
            <p>{{{{ n }}}}</p>
        {{% endfor %}}
    </div>
</td></tr></tbody>
</table>
</body>
</html>
"""

# ---------------------------------------------------------------- HTML assembly


def head_of(original: str, title_from: str | None = None) -> str:
    """The original document up to <body>, made offline and Hungarian."""
    head = original[: original.index("<body")]
    head = re.sub(r"<!--\[if lt IE 9\]>.*?<!\[endif\]-->", "", head, flags=re.DOTALL)
    head = re.sub(
        r"<link[^>]*bootstrap[^>]*>", BOOTSTRAP_LINK, head, flags=re.DOTALL | re.IGNORECASE
    )
    head = re.sub(r"<link[^>]*https?://[^>]*>", "", head, flags=re.DOTALL)
    head = re.sub(r"@import url\([^)]*\);?", "", head)
    head = re.sub(r"<!--[^>]*(?:cdn|font)[^>]*-->", "", head, flags=re.IGNORECASE)
    head = re.sub(r"<title>[^<]*</title>", "<title>Számla</title>", head)
    head = head.replace('lang="en"', 'lang="hu"')
    head = head.replace("./invoice", "invoice")
    if "https://" in head or "http://" in head.replace('http-equiv="', ""):
        raise ValueError("remote reference left in <head>")
    return re.sub(r"(<head>)", r'\1\n\t<base href="{{ base_href }}" />', head, count=1)


def tidy(text: str) -> str:
    lines_ = [line.rstrip() for line in text.replace("\r\n", "\n").split("\n")]
    return "\n".join(lines_).strip("\n") + "\n"


def copy_text(src: Path, dst: Path) -> None:
    dst.write_text(tidy(src.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")


def vendor_bootstrap(downloads: Path, target: Path) -> None:
    """Bootstrap 3.3.7 (twbs/bootstrap@v3.3.7, MIT) as the template's own local stylesheet.
    The copy gets a final newline (the repository's end-of-file hook would add it)."""
    src = downloads / BOOTSTRAP_DIR
    css = (src / "dist/css/bootstrap.min.css").read_bytes()
    (target / "bootstrap.min.css").write_bytes(css if css.endswith(b"\n") else css + b"\n")
    copy_text(src / "LICENSE", target / "LICENSE.bootstrap")


VINAY_PANE = "#invoice_pane{position:fixed;top:0;left:0;width:750px;height:100%;}"


def html_templates(downloads: Path) -> dict[str, str]:
    niraj = downloads / "nirajrajgor__html-invoice-templates"
    out = {
        "nirajrajgor-1": head_of((niraj / "invoice1/invoice1.html").read_text("utf-8")) + NIRAJ1,
        "nirajrajgor-2": head_of((niraj / "invoice2/invoice2.html").read_text("utf-8")) + NIRAJ2,
        "nirajrajgor-3": head_of((niraj / "invoice3/invoice3.html").read_text("utf-8")) + NIRAJ3,
        "barbosa89": head_of(
            (downloads / "barbosa89__invoice-template/invoice.bs3.html").read_text("utf-8")
        )
        + BARBOSA,
        "flowpayroll": head_of(
            (
                downloads
                / "FlowPayroll__flowpayroll-freelancer-invoice-templates/templates"
                / "invoice-template.html"
            ).read_text("utf-8")
        )
        + FLOWPAYROLL,
        "kimai-din5008": DIN5008,
    }
    vinay = head_of(
        (downloads / "vinay20045__simple-invoice-template/make_invoice.html").read_text("utf-8")
    )
    if VINAY_PANE not in vinay:
        raise ValueError("vinay20045: invoice pane rule not found")
    # A fixed, viewport-high pane is cut off after the first printed page.
    out["vinay20045"] = (
        vinay.replace(VINAY_PANE, "#invoice_pane{position:relative;top:0;left:0;width:750px;}")
        + VINAY
    )
    return out


# ---------------------------------------------------------------- DOCX


def ptext(p: Any) -> str:
    return "".join(t.text or "" for t in p.iter(w("t")))


def paragraphs(doc: Any) -> list[Any]:
    return [p for part in parts(doc) for p in part.iter(w("p"))]


def find(doc: Any, text: str) -> Any:
    found = [p for p in paragraphs(doc) if ptext(p) == text]
    if len(found) != 1:
        raise ValueError(f"expected one paragraph {text!r}, found {len(found)}")
    return found[0]


def replace_text(p: Any, old: str, new: str) -> None:
    """Replace `old` in a paragraph whose text may be split over runs; the new text goes into
    the run where `old` starts, so tabs and the other runs keep their place and formatting."""
    ts = list(p.iter(w("t")))
    joined = "".join(t.text or "" for t in ts)
    i = joined.find(old)
    if i < 0:
        raise ValueError(f"{old!r} not in {joined!r}")
    pos, first = 0, True
    for t in ts:
        txt = t.text or ""
        start, end = pos, pos + len(txt)
        pos = end
        a, b = max(i, start), min(i + len(old), end)
        if a < b:
            t.text = txt[: a - start] + (new if first else "") + txt[b - start :]
            t.set(XML_SPACE, "preserve")
            first = False


def relabel(doc: Any, pairs: Sequence[tuple[str, str]]) -> None:
    for old, new in pairs:
        replace_text(find(doc, old), old, new)


def setp(doc: Any, text: str, new_lines: Sequence[Line]) -> None:
    replace_paragraphs([find(doc, text)], new_lines)


def loop_row(doc: Any, marker: str, cells: Sequence[Sequence[Line]]) -> None:
    """The table row holding paragraph `marker` becomes the docxtpl item loop."""
    tr = next(a for a in find(doc, marker).iterancestors() if a.tag == w("tr"))
    tcs = tr.findall(w("tc"))
    for tc, cell_lines in zip(tcs, cells, strict=True):
        replace_paragraphs(tc.findall(w("p")), cell_lines)
    for tag, where in (("{%tr for item in items %}", "before"), ("{%tr endfor %}", "after")):
        row = copy.deepcopy(tr)
        for i, tc in enumerate(row.findall(w("tc"))):
            replace_paragraphs(tc.findall(w("p")), [tag if i == 0 else ""])
        tr.addprevious(row) if where == "before" else tr.addnext(row)


ITEM_VAT_DOCX = (
    "ÁFA {{ item.vat_rate }}{% if item.vat %}: {{ item.vat }}{% endif %}"
    "{% if item.gross %}, bruttó {{ item.gross }}{% endif %}"
)


def ids_lines(p: str, bank: bool = True) -> list[Line]:
    """Identifier lines; the first is always a paragraph, so a cell never ends up empty."""
    out: list[Line] = [f"{{% if {p}.tax_number %}}Adószám: {{{{ {p}.tax_number }}}}{{% endif %}}"]
    out += optional("Közösségi adószám", f"{p}.eu_vat_number")
    if bank:
        out += optional("Bankszámla", f"{p}.bank_account")
    return out


def docx_company(doc: Any) -> None:
    """Kimai 'docx-company/company-en.docx'."""
    setp(doc, "${template.company}", ["{{ seller.name }}"])
    cust = [find(doc, t) for t in ("${customer.name}", "${customer.address}")]
    vat = find(doc, "Vat ID: ${customer.vat}")
    blank = cust[1].getnext()
    replace_paragraphs([*cust, blank, vat], party("buyer"))
    relabel(doc, [("Date:", "Kelt:"), ("Service date:", "Teljesítés:")])
    setp(doc, "Invoice number:", ["Számlaszám:"])
    setp(doc, "Vat ID:", ["Adószám:"])
    setp(doc, "${invoice.date}", ["{{ issue_date }}"])
    month = find(doc, "${query.month")
    replace_paragraphs(
        [month, month.getnext(), month.getnext().getnext()], ["{{ delivery_date or '' }}"]
    )
    setp(doc, "${invoice.number}", ["{{ invoice_number }}"])
    setp(doc, "${template.vat_id}", ["{{ seller.tax_number or '' }}"])
    setp(doc, "${template.title}", ["{{ title }}"])
    setp(doc, "Dear ladies and gentlemen,", ["Tisztelt Hölgyem/Uram!"])
    setp(
        doc,
        "we thank you for your order and charge for our services: ",
        ["Köszönjük megrendelését, szolgáltatásainkat az alábbiak szerint számlázzuk:"],
    )
    for old, new in (
        ("Description", "Megnevezés"),
        ("Amount", "Mennyiség"),
        ("Unit price", "Egységár"),
        ("Total price", "Nettó ár"),
        ("Invoice amount (net)", "Nettó összesen"),
        ("${invoice.vat} % sales tax", "ÁFA"),
        ("Total", "Fizetendő"),
        ("${invoice.subtotal}", "{{ total_net }} {{ currency }}"),
        ("${invoice.tax}", "{{ total_vat }} {{ currency }}"),
        ("${invoice.total}", "{{ total_gross }} {{ currency }}"),
    ):
        setp(doc, old, [new])
    loop_row(
        doc,
        "${entry.description}",
        [
            ["{{ item.description }}", ITEM_VAT_DOCX],
            ["{{ item.quantity }} {{ item.unit or '' }}"],
            ["{{ item.unit_price }}"],
            ["{{ item.net }}"],
        ],
    )
    setp(
        doc,
        "${template.payment_terms}",
        [
            *optional("Fizetési határidő", "due_date"),
            *optional("Fizetési mód", "payment"),
            "Pénznem: {{ currency }}",
            *notes_block(),
        ],
    )
    setp(
        doc,
        "Address ${template.company}${template.address}",
        [
            "Cím",
            "{{ seller.name }}",
            "{{ seller.address or '' }}",
            *optional("Közösségi adószám", "seller.eu_vat_number"),
        ],
    )
    setp(
        doc,
        "Bank account ${template.payment_details}",
        ["Bankszámla", "{{ seller.bank_account or '' }}"],
    )


def docx_project(doc: Any) -> None:
    """Kimai 'docx-project/project-en.docx'."""
    header = find(doc, "${template.title}Date: ${invoice.date}")
    replace_text(header, "${template.title}", "{{ title }}")
    replace_text(header, "Date: ${invoice.date}", "Kelt: {{ issue_date }}")
    for role, label, who in (
        ("customer.company", "Vevő", "buyer"),
        ("template.company", "Eladó", "seller"),
    ):
        first = find(doc, f"{'To' if who == 'buyer' else 'From'}${{{role}}}")
        replace_paragraphs(
            [first, first.getnext()],
            [
                label,
                f"{{{{ {who}.name }}}}",
                f"{{%p for line in {who}.address_lines %}}",
                "{{ line }}",
                "{%p endfor %}",
            ],
        )
    setp(doc, "VAT ID: ${customer.vat}", ids_lines("buyer"))
    setp(doc, "VAT ID: ${template.vat_id}", ids_lines("seller", bank=False))
    number = find(doc, "Invoice Number: ${invoice.number}")
    replace_paragraphs(
        [number, number.getnext(), number.getnext().getnext()],
        [
            "Számlaszám: {{ invoice_number }}",
            *optional("Teljesítés", "delivery_date"),
            *optional("Fizetési határidő", "due_date"),
        ],
    )
    setp(doc, "Contact", ["Fizetés"])
    setp(
        doc,
        "${template.contact}",
        ["{% if payment %}Fizetési mód: {{ payment }}{% endif %}", "Pénznem: {{ currency }}"],
    )
    setp(doc, "Bank account", ["Bankszámla"])
    setp(doc, "${template.payment_details}", ["{{ seller.bank_account or '' }}"])
    setp(doc, "Project: ${project.name}", [*notes_block(), ""])
    for old, new in (
        ("Date", "Ssz."),
        ("Activity", "ÁFA"),
        ("Description", "Megnevezés"),
        ("Unit price", "Egységár"),
        ("Quantity", "Mennyiség"),
        ("Total price", "Nettó ár"),
        ("Subtotal", "Nettó összesen"),
        ("Tax (${invoice.vat}%)", "ÁFA"),
        ("Total", "Fizetendő"),
        ("${invoice.subtotal}", "{{ total_net }} {{ currency }}"),
        ("${invoice.tax}", "{{ total_vat }} {{ currency }}"),
        ("${invoice.total}", "{{ total_gross }} {{ currency }}"),
        ("${template.payment_terms}", "Köszönjük megrendelését!"),
    ):
        setp(doc, old, [new])
    loop_row(
        doc,
        "${entry.date}",
        [
            ["{{ item.no }}"],
            [
                "{{ item.vat_rate }}{% if item.vat %}: {{ item.vat }}{% endif %}",
                "{% if item.gross %}bruttó {{ item.gross }}{% endif %}",
            ],
            ["{{ item.description }}"],
            ["{{ item.unit_price }}"],
            ["{{ item.quantity }} {{ item.unit or '' }}"],
            ["{{ item.net }}"],
        ],
    )
    page = find(doc, "Page 1 of 2")
    replace_text(page, "Page ", "Oldal ")
    replace_text(page, " of ", " / ")


def check_docx(doc: Any) -> None:
    xml = "".join(etree.tostring(part, encoding="unicode") for part in parts(doc))
    left = re.findall(r"\$\{[^}]*\}?", " ".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", xml)))
    if left or "${" in xml:
        raise ValueError(f"placeholder left: {left}")


# ---------------------------------------------------------------- XLSX


def fit_one_page_wide(ws: Any) -> None:
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.page_setup.paperSize = ws.PAPERSIZE_A4


def wrap(cell: Any) -> None:
    a = copy.copy(cell.alignment)
    cell.alignment = Alignment(
        horizontal=a.horizontal, vertical=a.vertical or "top", wrap_text=True
    )


def xlsx_letter(ws: Any) -> None:
    """Kimai 'xlsx-letter-de/xlsx-letter.xlsx'."""
    # Item rows are repeated on fill; a merged D:E range would not be, so VAT rate (D) and
    # VAT amount / gross (E) get a column each.
    for rng in ("D53:E53", "D54:E54"):
        ws.unmerge_cells(rng)
    values = {
        "A1": "{{ seller.name }}",
        "A3": "{{ buyer.name }}",
        "A4": "{{ buyer.address or '' }}",
        "A5": "{% if buyer.tax_number %}Adószám: {{ buyer.tax_number }}{% endif %}",
        "A6": "{% if buyer.eu_vat_number %}Közösségi adószám: {{ buyer.eu_vat_number }}{% endif %}",
        "E3": "Kelt:",
        "F3": "{{ issue_date }}",
        "E4": "{% if delivery_date %}Teljesítés:{% endif %}",
        "F4": "{{ delivery_date or '' }}",
        "E5": "{% if due_date %}Fizetési határidő:{% endif %}",
        "F5": "{{ due_date or '' }}",
        "E6": "Számlaszám:",
        "F6": "{{ invoice_number }}",
        "A10": "{{ title }}",
        "A13": "Tisztelt Hölgyem/Uram!",
        "A15": "Köszönöm megbízását, amelyet a(z) {{ buyer.name }} részére teljesítettem.",
        "A18": "A tárgyidőszakban tevékenységem során az alábbi költségek merültek fel:",
        "A21": "Nettó összeg:",
        "B21": "{{ total_net }}",
        "E21": "Pénznem:",
        "F21": "{{ currency }}",
        "A22": "ÁFA:",
        "B22": "{{ total_vat }}",
        "A23": "{% if payment %}Fizetési mód:{% endif %}",
        "B23": "{{ payment or '' }}",
        "A25": "Fizetendő:",
        "B25": "{{ total_gross }} {{ currency }}",
        "A29": "Tevékenységeim és az esetleg felmerült további költségek részletes",
        "A30": "felsorolását a tételes elszámolás tartalmazza.",
        "A31": "{{ notes|join(' ') }}",
        "A33": "Kérem, az összeget utalja át az alább megadott bankszámlára",
        "A34": "a fizetési határidőig.",
        "A38": "Tisztelettel:",
        "A41": "Ez a számla elektronikusan készült,",
        "A42": "aláírás nélkül is érvényes.",
        "A44": "{{ seller.name }}",
        "A47": "Cím",
        "E47": "Bankszámla és adószám",
        "A48": "{{ seller.name }}",
        "E48": "{% if seller.bank_account %}Bankszámla: {{ seller.bank_account }}{% endif %}",
        "A49": "{{ seller.address or '' }}",
        "E49": "{% if seller.tax_number %}Adószám: {{ seller.tax_number }}{% endif %}",
        "E50": "{% if seller.eu_vat_number %}Közösségi adószám: {{ seller.eu_vat_number }}"
        "{% endif %}",
        "A52": "Tételes elszámolás",
        "E52": "{{ buyer.name }}",
        "F52": None,
        "A53": "Megnevezés",
        "B53": "Menny.",
        "C53": "Egységár",
        "D53": "ÁFA",
        "E53": "ÁFA összeg / bruttó",
        "F53": "Nettó",
        "A54": "{{ item.description }}",
        "B54": "{{ item.quantity }} {{ item.unit or '' }}",
        "C54": "{{ item.unit_price }}",
        "D54": "{{ item.vat_rate }}",
        "E54": "{{ item.vat or '' }}{% if item.gross %} / {{ item.gross }}{% endif %}",
        "F54": "{{ item.net }}",
        "G54": None,
    }
    for coord, value in values.items():
        ws[coord] = value
    for coord in ("A31", "A54", "E54"):
        wrap(ws[coord])
    for coord in ("C54", "D54", "E54"):
        ws[coord].number_format = "General"
    ws.delete_rows(56, ws.max_row)  # formatted but empty rows down to 555 would print
    fit_one_page_wide(ws)


def xlsx_simple(ws: Any) -> None:
    """Kimai 'xlsx-simple/spreadsheet.xlsx': the label/value head grows by the rows a
    Hungarian invoice needs, in the same pattern; totals and notes go below the items."""
    ws.insert_rows(4, 2)  # seller id rows after 'From'
    ws.insert_rows(3, 3)  # buyer address and id rows after 'Customer'
    ws.insert_rows(12, 3)  # due date, payment, currency after the invoice rows
    head = [
        ("{{ seller.name }}", None, None),
        ("Vevő:", "{{ buyer.name }}", None),
        ("{% if buyer.address %}Vevő címe:{% endif %}", "{{ buyer.address or '' }}", None),
        (
            "{% if buyer.tax_number %}Vevő adószáma:{% endif %}",
            "{{ buyer.tax_number or '' }}",
            None,
        ),
        (
            "{% if buyer.eu_vat_number %}Vevő közösségi adószáma:{% endif %}",
            "{{ buyer.eu_vat_number or '' }}",
            None,
        ),
        ("Eladó:", "{{ seller.address or '' }}", None),
        ("Eladó adószáma:", "{{ seller.tax_number or '' }}", None),
        (
            "{% if seller.eu_vat_number %}Közösségi adószám:{% endif %}",
            "{{ seller.eu_vat_number or '' }}",
            None,
        ),
        ("Kelt:", "{{ issue_date }}", None),
        ("{% if delivery_date %}Teljesítés:{% endif %}", "{{ delivery_date or '' }}", None),
        ("Számlaszám:", "{{ invoice_number }}", None),
        ("{% if due_date %}Fizetési határidő:{% endif %}", "{{ due_date or '' }}", None),
        ("{% if payment %}Fizetési mód:{% endif %}", "{{ payment or '' }}", None),
        ("Pénznem:", "{{ currency }}", None),
        (
            "{% if seller.bank_account %}Bankszámla:{% endif %}",
            "{{ seller.bank_account or '' }}",
            None,
        ),
    ]
    bold, plain = copy.copy(ws.cell(1, 1).font), copy.copy(ws.cell(2, 1).font)
    for r, row in enumerate(head, 1):
        for c, value in enumerate(row, 1):
            ws.cell(r, c).value = value
            ws.cell(r, c).font = copy.copy(bold if r == 1 else plain)
    title_row = 17
    if ws.cell(title_row, 1).value != "${template.title}":
        raise ValueError("xlsx-simple: unexpected layout")
    ws.cell(title_row, 1).value = "{{ title }}"
    header = [
        "Ssz.",
        "Megnevezés",
        "Mennyiség",
        "Egység",
        "Nettó egységár",
        "ÁFA kulcs",
        "Nettó",
        "ÁFA",
        "Bruttó",
        None,
    ]
    item = [
        "{{ item.no }}",
        "{{ item.description }}",
        "{{ item.quantity }}",
        "{{ item.unit or '' }}",
        "{{ item.unit_price }}",
        "{{ item.vat_rate }}",
        "{{ item.net }}",
        "{{ item.vat or '' }}",
        "{{ item.gross or '' }}",
        None,
    ]
    for c, (h, v) in enumerate(zip(header, item, strict=True), 1):
        ws.cell(19, c).value = h
        ws.cell(20, c).value = v
    wrap(ws.cell(20, 2))
    for r, (label, value) in enumerate(
        [
            ("Nettó összesen:", "{{ total_net }}"),
            ("ÁFA összesen:", "{{ total_vat }}"),
            ("Fizetendő:", "{{ total_gross }} {{ currency }}"),
            ("{{ notes|join(' ') }}", None),
        ],
        22,
    ):
        ws.cell(r, 1).value, ws.cell(r, 2).value = label, value
        ws.cell(r, 1).font, ws.cell(r, 2).font = copy.copy(plain), copy.copy(plain)
    for r in range(1, 26):
        ws.row_dimensions[r].height = None
    # The buyer name and address sit on rows of their own and column B is wide enough for
    # both and for the item descriptions (they wrap there instead of being cut mid-word).
    for col, width in {"B": 44, "E": 15, "F": 11}.items():
        ws.column_dimensions[col].width = width
    ws.title = "Munka1"  # the page header prints the sheet name (&A)
    ws.oddFooter.center.text = "&P. oldal"
    fit_one_page_wide(ws)
    ws.page_setup.orientation = "landscape"  # ten columns: portrait would print tiny


def check_xlsx(ws: Any) -> None:
    for row in ws.iter_rows():
        for c in row:
            if isinstance(c.value, str) and ("${" in c.value or c.value.startswith("=")):
                raise ValueError(f"{c.coordinate}: {c.value!r} left")


# ---------------------------------------------------------------- sources

KIMAI = ("kimai/invoice-templates", "7c99b6a82f53e824cc0a318537eaa282ebe1f044")
NIRAJ = ("nirajrajgor/html-invoice-templates", "a841e79e53bc46ba7e4ca1d70ffc9d33fa04dce9")
BOOTSTRAP_NOTE = (
    "Its stylesheet Bootstrap 3.3.7, loaded from a CDN in the original, is a local copy:\n"
    "  `bootstrap.min.css` from https://github.com/twbs/bootstrap at tag v3.3.7 (commit\n"
    "  0b9c4a4007c44201dce9a6cc1a38407005c26c86, `dist/css/bootstrap.min.css`, git blob\n"
    "  ed3905e0e0c91d4ed7d8aa14412dffeb038745ff, plus a final newline), MIT, license in\n"
    "  `LICENSE.bootstrap`."
)
NIRAJ_CHANGES = (
    "Remote font (Montserrat) and scripts removed (the page's own editing tools: edit bar, row\n"
    "  buttons, logo upload), the sample logo `Acme.png` dropped. "
)
SOURCES: dict[str, dict[str, Any]] = {
    "kimai-din5008": {
        "repo": KIMAI,
        "path": "din5008-invoice/din5008-invoice.pdf.twig",
        "license_dir": "kimai__invoice-templates",
        "changes": (
            "Twig rewritten as Jinja by hand; labels translated to Hungarian. The mPDF page\n"
            "  header (seller name band, fold and hole marks) and footer (seller address, tax\n"
            "  numbers, bank account), which sit in an HTML comment that a browser never shows,\n"
            "  are fixed elements; mPDF's page margins (90 mm on the first page, 45 mm after,\n"
            "  30 mm at the bottom) are a repeating table header/footer on a zero-margin page; the\n"
            "  address window and details block, absolutely positioned in mPDF, are side by side\n"
            "  in the flow so a longer details list cannot run into the title. The footer's\n"
            "  contact column holds the tax numbers (the schema has no contact data); the page\n"
            "  number (mPDF-only) and the logo slot are dropped; tax rows per rate become one VAT\n"
            "  total row. Styles are the template's own."
        ),
    },
    "kimai-docx-company": {
        "repo": KIMAI,
        "path": "docx-company/company-en.docx",
        "license_dir": "kimai__invoice-templates",
        "changes": (
            "`${...}` placeholders replaced by docxtpl tags of the shared context, English text\n"
            "  translated (salutation and closing lines included), the item row made a docxtpl\n"
            "  row loop; payment terms hold due date, payment method, currency and notes\n"
            "  (scripts/adapt_external2_templates.py). Layout, fonts and tables are the\n"
            "  template's own."
        ),
    },
    "kimai-docx-project": {
        "repo": KIMAI,
        "path": "docx-project/project-en.docx",
        "license_dir": "kimai__invoice-templates",
        "changes": (
            "`${...}` placeholders replaced by docxtpl tags, labels translated; the info row\n"
            "  holds number, delivery and due date / payment method and currency (the 'Contact'\n"
            "  column) / bank account; the project line holds the notes; the 6-column item table\n"
            "  shows no., VAT, description (in the wide column), unit price, quantity, net "
            "(scripts/adapt_external2_templates.py).\n  Layout, fonts and tables are the "
            "template's own."
        ),
    },
    "kimai-xlsx-letter": {
        "repo": KIMAI,
        "path": "xlsx-letter-de/xlsx-letter.xlsx",
        "license_dir": "kimai__invoice-templates",
        "changes": (
            "`${...}` placeholders and formulas replaced by Jinja cells, German text translated;\n"
            "  the cost summary (Arbeitslohn / Km-Pauschale / Sachkosten / Gesamt) shows net,\n"
            "  VAT, payment method and gross total; the itemised list (Einzelnachweise) shows\n"
            "  description, quantity, unit price, VAT rate, VAT amount / gross, net (the merged\n"
            "  activity column D:E is split, as item rows are repeated); the hidden helper\n"
            "  column G is emptied; print area set and the sheet fitted to one page wide\n"
            "  (scripts/adapt_external2_templates.py). Cell layout and fonts are the template's\n"
            "  own."
        ),
    },
    "kimai-xlsx-simple": {
        "repo": KIMAI,
        "path": "xlsx-simple/spreadsheet.xlsx",
        "license_dir": "kimai__invoice-templates",
        "changes": (
            "`${...}` placeholders replaced by Jinja cells; the label/value head gets rows for\n"
            "  the tax numbers, delivery and due date, payment method and currency in the same\n"
            "  pattern; the 10-column time-sheet table becomes 9 item columns; net, VAT and gross\n"
            "  totals and the notes go below the items (where the ODS version of the same\n"
            "  template has its totals); sheet renamed Munka1 and the page footer translated (the\n"
            "  header prints the sheet name); printed landscape, fitted to one page wide\n"
            "  (scripts/adapt_external2_templates.py). Fix after the first set-2 build: the buyer\n"
            "  address moved from the cell next to the buyer name to its own row (the extractor\n"
            "  glued the two), and columns B (descriptions, names), E and F were widened so long\n"
            "  names and item descriptions are not cut or split mid-word."
        ),
    },
    "nirajrajgor-1": {
        "repo": NIRAJ,
        "path": "invoice1/invoice1.html + invoice1.css",
        "license_dir": "nirajrajgor__html-invoice-templates",
        "css": "invoice1/invoice1.css",
        "bootstrap": True,
        "changes": NIRAJ_CHANGES + "Labels translated, sample values replaced by Jinja\n"
        "  tags; 'Reference' holds delivery and due date, payment method and currency; the\n"
        "  footer's web / e-mail / phone columns hold seller name, tax number and bank account;\n"
        "  values the 3-column table has no column for share a cell; 'Terms' holds the notes.",
    },
    "nirajrajgor-2": {
        "repo": NIRAJ,
        "path": "invoice2/invoice2.html + invoice2.css",
        "license_dir": "nirajrajgor__html-invoice-templates",
        "css": "invoice2/invoice2.css",
        "bootstrap": True,
        "changes": NIRAJ_CHANGES + "Only the invoice page is used (the file also has a\n"
        "  proposal page, which it hides when printing an invoice). Labels translated, sample\n"
        "  values replaced by Jinja tags; the sender's subtitle and city hold address and tax\n"
        "  numbers; number, dates and payment method go under the title; the footer columns\n"
        "  hold seller name, bank account and currency; notes go above the footer.",
    },
    "nirajrajgor-3": {
        "repo": NIRAJ,
        "path": "invoice3/invoice3.html + invoice3.css",
        "license_dir": "nirajrajgor__html-invoice-templates",
        "css": "invoice3/invoice3.css",
        "bootstrap": True,
        "changes": NIRAJ_CHANGES + "Labels translated, sample values replaced by Jinja\n"
        "  tags; the 'Discount' row shows the VAT total; the 'Note' column holds delivery and\n"
        "  due date, payment method and the notes; the To / From blocks hold the tax numbers.",
    },
    "barbosa89": {
        "repo": ("barbosa89/invoice-template", "0f7e9d66908b2c422821d408837240af81a199a3"),
        "path": "invoice.bs3.html",
        "license_dir": "barbosa89__invoice-template",
        "bootstrap": True,
        "changes": (
            "Demo notice and scripts removed; the sample QR code and signature images and the\n"
            "  'Page 1 of 1' line dropped; labels translated, sample values replaced by Jinja\n"
            "  tags; the sidebar holds number, dates, payment terms (method, currency) and the\n"
            "  bank account; the note paragraph holds the notes; the discount row is dropped."
        ),
    },
    "flowpayroll": {
        "repo": (
            "FlowPayroll/flowpayroll-freelancer-invoice-templates",
            "adfcf5fdbf95b96e9be9c842f08f10f9d8d78dba",
        ),
        "path": "templates/invoice-template.html",
        "license_dir": "FlowPayroll__flowpayroll-freelancer-invoice-templates",
        "changes": (
            "Labels translated, sample values replaced by Jinja tags; the payment box keeps\n"
            "  bank account and payment method (its USDT line and crypto warning are dropped);\n"
            "  the terms line holds the notes; the footer's template credit is replaced by the\n"
            "  seller's name and address. Markup and stylesheet are the template's own."
        ),
    },
    "vinay20045": {
        "repo": ("vinay20045/simple-invoice-template", "f22d128f1cb1b3dce35e08ad623282ed8df52808"),
        "path": "make_invoice.html",
        "license_dir": "vinay20045__simple-invoice-template",
        "changes": (
            "The settings form, its script, the print button, the promotional box, the remote\n"
            "  font (Open Sans; the page asks for Courier first) and the CDN barcode script are\n"
            "  removed; values the script filled into the invoice pane are Jinja tags; the pane\n"
            "  is positioned relatively instead of fixed at viewport height (a fixed pane is cut\n"
            "  off after the first printed page); 'Total Units', 'Others' and 'Discount' rows are\n"
            "  replaced by payment method or dropped. Labels translated."
        ),
    },
}

SOURCE_MD = """# {name}

- Origin: https://github.com/{repo}, commit {commit}, `{path}`
- License: MIT (see LICENSE in this directory)
- Changes: {changes}
"""

DOCX = {"kimai-docx-company": docx_company, "kimai-docx-project": docx_project}
XLSX = {"kimai-xlsx-letter": xlsx_letter, "kimai-xlsx-simple": xlsx_simple}


def main(downloads: Path, out_dir: Path) -> None:
    htmls = html_templates(downloads)
    for name, src in SOURCES.items():
        target = out_dir / name
        if target.exists():
            shutil.rmtree(target)
        target.mkdir(parents=True)
        repo_dir = downloads / src["license_dir"]
        if name in htmls:
            (target / "template.html").write_text(tidy(htmls[name]), encoding="utf-8", newline="\n")
        elif name in DOCX:
            doc = Document(str(repo_dir / src["path"]))
            DOCX[name](doc)
            check_docx(doc)
            doc.save(str(target / "template.docx"))
        else:
            wb = load_workbook(repo_dir / src["path"])
            XLSX[name](wb.active)
            check_xlsx(wb.active)
            wb.save(target / "template.xlsx")
        if "css" in src:
            copy_text(repo_dir / src["css"], target / Path(src["css"]).name)
        changes = src["changes"]
        if src.get("bootstrap"):
            vendor_bootstrap(downloads, target)
            changes += "\n  " + BOOTSTRAP_NOTE
        copy_text(repo_dir / "LICENSE", target / "LICENSE")
        repo, commit = src["repo"]
        (target / "SOURCE.md").write_text(
            SOURCE_MD.format(
                name=name, repo=repo, commit=commit, path=src["path"], changes=changes
            ),
            encoding="utf-8",
            newline="\n",
        )
        print(f"{target}: ok")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))

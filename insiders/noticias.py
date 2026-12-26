"""Notícias e agenda econômica para o InvestTale.

Notícias: só título, data, fonte e link (sem copiar o texto), de fontes públicas:
  - Agência Brasil (editoria de economia, RSS)
  - Banco Central (notas à imprensa, Atom)
  - IBGE (notícias e releases, API pública)
Agenda: próximas divulgações do IBGE (IPCA, PIB, desemprego...), decisões do Copom,
vencimentos de opções e feriados da B3.

Uso:  python noticias.py [pasta_saida]   -> gera <pasta_saida>/noticias.json
Só usa a biblioteca padrão do Python.
"""
import json
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape

BRT = timezone(timedelta(hours=-3))
UA = {'User-Agent': 'investtale-dados/1.0 (site educativo)'}
MAX_NOTICIAS = 30
DIAS_AGENDA = 30

# Decisões do Copom (2º dia de cada reunião). Atualize quando o BC divulgar o calendário do ano seguinte.
COPOM = ['2026-12-09', '2027-01-27', '2027-03-17', '2027-04-28', '2027-06-16',
         '2027-08-04', '2027-09-22', '2027-10-27', '2027-12-08']
# Dias sem pregão na B3 (mesma lista de horarios-b3.js).
FERIADOS_B3 = {
    '2026-12-24': 'Véspera de Natal', '2026-12-25': 'Natal', '2026-12-31': 'Último dia do ano',
    '2027-01-01': 'Confraternização Universal', '2027-02-08': 'Carnaval', '2027-02-09': 'Carnaval',
    '2027-03-26': 'Sexta-feira Santa', '2027-04-21': 'Tiradentes', '2027-05-27': 'Corpus Christi',
    '2027-09-07': 'Independência do Brasil', '2027-10-12': 'Nossa Senhora Aparecida', '2027-11-02': 'Finados',
    '2027-11-15': 'Proclamação da República', '2027-12-24': 'Véspera de Natal', '2027-12-31': 'Último dia do ano',
}
FERIADOS_EN = {
    'Véspera de Natal': 'Christmas Eve', 'Natal': 'Christmas', 'Último dia do ano': "New Year's Eve",
    'Confraternização Universal': "New Year's Day", 'Carnaval': 'Carnival', 'Sexta-feira Santa': 'Good Friday',
    'Tiradentes': 'Tiradentes Day', 'Corpus Christi': 'Corpus Christi', 'Independência do Brasil': 'Independence Day',
    'Nossa Senhora Aparecida': 'Our Lady of Aparecida', 'Finados': "All Souls' Day",
    'Proclamação da República': 'Republic Day',
}
# Bolsas dos EUA (calendário oficial da NYSE; mesma lista de horarios-b3.js). meio=True: fecha às 13h de NY.
FERIADOS_EUA = {
    '2026-11-26': ('Ação de Graças', 'Thanksgiving', False),
    '2026-11-27': ('Black Friday', 'Black Friday', True),
    '2026-12-24': ('Véspera de Natal', 'Christmas Eve', True),
    '2026-12-25': ('Natal', 'Christmas', False),
    '2027-01-01': ('Ano-Novo', "New Year's Day", False),
    '2027-01-18': ('Martin Luther King Jr.', 'Martin Luther King Jr. Day', False),
    '2027-02-15': ('Dia dos Presidentes', "Washington's Birthday", False),
    '2027-03-26': ('Sexta-feira Santa', 'Good Friday', False),
    '2027-05-31': ('Memorial Day', 'Memorial Day', False),
    '2027-06-18': ('Juneteenth', 'Juneteenth', False),
    '2027-07-05': ('Independência dos EUA', 'Independence Day', False),
    '2027-09-06': ('Dia do Trabalho', 'Labor Day', False),
    '2027-11-25': ('Ação de Graças', 'Thanksgiving', False),
    '2027-11-26': ('Black Friday', 'Black Friday', True),
    '2027-12-24': ('Natal', 'Christmas', False),
}
# Indicadores do IBGE que entram na agenda: trecho do título -> (nome PT, nome EN)
IBGE_AGENDA = [
    (r'^índice nacional de preços ao consumidor amplo 15$', ('IPCA-15 (prévia da inflação)', 'IPCA-15 (inflation preview)')),
    (r'^índice nacional de preços ao consumidor amplo$', ('IPCA (inflação oficial)', 'IPCA (official inflation)')),
    (r'^sistema de contas nacionais trimestrais$', ('PIB trimestral', 'Quarterly GDP')),
    (r'domicílios contínua mensal$', ('Desemprego (PNAD Contínua)', 'Unemployment (PNAD)')),
    (r'produção física - brasil$', ('Produção industrial', 'Industrial production')),
    (r'^pesquisa mensal de comércio$', ('Vendas no varejo', 'Retail sales')),
    (r'^pesquisa mensal de serviços$', ('Setor de serviços', 'Services sector')),
]
PALAVRAS_IBGE = re.compile(r'infla|ipca|pib|desemprego|desocupa|indústria|industrial|varejo|comércio|serviços|preço|renda|emprego', re.I)


def baixar(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def limpar(t):
    return re.sub(r'\s+', ' ', unescape(re.sub(r'<[^>]+>', ' ', t or ''))).strip()


def agencia_brasil():
    raiz = ET.fromstring(baixar('https://agenciabrasil.ebc.com.br/rss/economia/feed.xml'))
    for it in raiz.iter('item'):
        try:
            quando = parsedate_to_datetime(it.findtext('pubDate')).astimezone(BRT)
        except Exception:
            continue
        yield {'titulo': limpar(it.findtext('title')), 'link': (it.findtext('link') or '').strip(),
               'fonte': 'Agência Brasil', 'data': quando.isoformat(timespec='minutes')}


def banco_central():
    ns = {'a': 'http://www.w3.org/2005/Atom'}
    raiz = ET.fromstring(baixar('https://www.bcb.gov.br/api/feed/sitebcb/sitefeeds/notasImprensa'))
    for e in raiz.findall('a:entry', ns):
        link = e.find('a:link', ns)
        try:
            quando = datetime.fromisoformat(e.findtext('a:updated', namespaces=ns)).astimezone(BRT)
        except Exception:
            continue
        yield {'titulo': limpar(e.findtext('a:title', namespaces=ns)), 'link': link.get('href') if link is not None else '',
               'fonte': 'Banco Central', 'data': quando.isoformat(timespec='minutes')}


def ibge_noticias():
    d = json.loads(baixar('https://servicodados.ibge.gov.br/api/v3/noticias/?qtd=40'))
    for it in d.get('items', []):
        titulo = limpar(it.get('titulo'))
        if not PALAVRAS_IBGE.search(titulo + ' ' + (it.get('editorias') or '')):
            continue
        try:
            quando = datetime.strptime(it['data_publicacao'], '%d/%m/%Y %H:%M:%S').replace(tzinfo=BRT)
        except Exception:
            continue
        yield {'titulo': titulo, 'link': it.get('link', ''), 'fonte': 'IBGE', 'data': quando.isoformat(timespec='minutes')}


def agenda_ibge(hoje):
    fim = hoje + timedelta(days=DIAS_AGENDA)
    url = f'https://servicodados.ibge.gov.br/api/v3/calendario/?qtd=300&de={hoje:%m-%d-%Y}&ate={fim:%m-%d-%Y}'
    vistos = set()
    for it in json.loads(baixar(url)).get('items', []):
        titulo = (it.get('titulo') or '').strip().lower()
        for padrao, (pt, en) in IBGE_AGENDA:
            if re.search(padrao, titulo):
                try:
                    quando = datetime.strptime(it['data_divulgacao'], '%d/%m/%Y %H:%M:%S')
                except Exception:
                    break
                chave = (quando.date(), pt)
                if chave not in vistos:
                    vistos.add(chave)
                    # a API do calendário traz 12:00 como hora genérica; o IBGE divulga às 9h
                    hora = '09:00' if quando.strftime('%H:%M') == '12:00' else quando.strftime('%H:%M')
                    yield {'data': quando.date().isoformat(), 'hora': hora, 'tipo': 'ibge',
                           'titulo': pt, 'titulo_en': en, 'fonte': 'IBGE'}
                break


def vencimento_opcoes(a, m):
    d = date(a, m, 1)
    d += timedelta(days=(4 - d.weekday()) % 7 + 14)  # 3ª sexta-feira
    while d.isoformat() in FERIADOS_B3:
        d -= timedelta(days=1)
    return d


def agenda_fixa(hoje):
    fim = hoje + timedelta(days=DIAS_AGENDA)
    for d in COPOM:
        if hoje.isoformat() <= d <= fim.isoformat():
            yield {'data': d, 'hora': '18:30', 'tipo': 'copom', 'titulo': 'Copom: decisão da taxa Selic',
                   'titulo_en': 'Copom: Selic rate decision', 'fonte': 'Banco Central'}
        # Ata: terça-feira seguinte à decisão (6 dias depois), às 8h; se for feriado, no dia seguinte
        # (ex.: a ata da reunião de 26–27/10/2027 sai na quarta, 03/11, por causa de Finados)
        dia_ata = date.fromisoformat(d) + timedelta(days=6)
        while dia_ata.isoformat() in FERIADOS_B3:
            dia_ata += timedelta(days=1)
        ata = dia_ata.isoformat()
        if hoje.isoformat() <= ata <= fim.isoformat():
            yield {'data': ata, 'hora': '08:00', 'tipo': 'copom', 'titulo': 'Ata do Copom',
                   'titulo_en': 'Copom minutes', 'fonte': 'Banco Central'}
    for d, nome in FERIADOS_B3.items():
        if hoje.isoformat() <= d <= fim.isoformat():
            yield {'data': d, 'hora': '', 'tipo': 'feriado', 'titulo': f'B3 fechada ({nome})',
                   'titulo_en': f'B3 closed ({FERIADOS_EN.get(nome, nome)})', 'fonte': 'B3'}
    for d, (pt, en, meio) in FERIADOS_EUA.items():
        if hoje.isoformat() <= d <= fim.isoformat() and d not in FERIADOS_B3:  # só importa se a B3 abre
            if meio:
                yield {'data': d, 'hora': '15:00', 'tipo': 'eua', 'titulo': f'EUA: bolsa fecha mais cedo ({pt})',
                       'titulo_en': f'US: early close at 1 p.m. ET ({en})', 'fonte': 'NYSE'}
            else:
                yield {'data': d, 'hora': '', 'tipo': 'eua', 'titulo': f'EUA: bolsa fechada ({pt}) – menor liquidez',
                       'titulo_en': f'US markets closed ({en}) – lower liquidity', 'fonte': 'NYSE'}
    for i in range(3):
        m = (hoje.month - 1 + i) % 12 + 1
        a = hoje.year + (hoje.month - 1 + i) // 12
        v = vencimento_opcoes(a, m)
        if hoje <= v <= fim:
            yield {'data': v.isoformat(), 'hora': '', 'tipo': 'opcoes', 'titulo': 'Vencimento de opções sobre ações',
                   'titulo_en': 'Stock options expiration', 'fonte': 'B3'}


def main(saida):
    agora = datetime.now(BRT)
    noticias, erros = [], []
    for nome, fonte in (('Agência Brasil', agencia_brasil), ('Banco Central', banco_central), ('IBGE', ibge_noticias)):
        try:
            noticias += [n for n in fonte() if n['titulo'] and n['link']]
        except Exception as e:
            erros.append(f'{nome}: {e}')
    noticias.sort(key=lambda n: n['data'], reverse=True)

    agenda = list(agenda_fixa(agora.date()))
    try:
        agenda += list(agenda_ibge(agora.date()))
    except Exception as e:
        erros.append(f'IBGE calendário: {e}')
    agenda.sort(key=lambda a: (a['data'], a['hora'] or '99'))

    resultado = {'gerado': agora.isoformat(timespec='minutes'), 'noticias': noticias[:MAX_NOTICIAS],
                 'agenda': agenda, 'erros': erros}
    os.makedirs(saida, exist_ok=True)
    destino = os.path.join(saida, 'noticias.json')
    with open(destino, 'w', encoding='utf-8') as f:
        json.dump(resultado, f, ensure_ascii=False, indent=1)
    print(f'{destino}: {len(noticias)} notícias, {len(agenda)} eventos na agenda' + (f'; erros: {erros}' if erros else ''))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'dados')

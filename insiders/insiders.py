"""Movimentações de insiders (art. 11 da Resolução CVM 44, antigo formulário da Instrução 358).

Baixa os dados abertos da CVM e gera dados/insiders.json com as negociações do último MÊS
completo: as empresas em que os insiders mais compraram e mais venderam, com valor, quantidade
e quem negociou (controlador, conselho, diretoria...). Só usa a biblioteca padrão do Python.

Por que por mês (30/12/2026): as empresas têm até o dia 10 para informar o mês anterior. A versão
antiga olhava só os últimos dias de entrega e cortava em 10 empresas pelo valor bruto, e perdia
quem entregou antes e as maiores compras líquidas (ex.: EZTC3 e CURY3 em novembro/2026).

Também gera dados/insiders-historico.json: todos os comunicados com compras/vendas
entregues desde 1º de janeiro do ano anterior, em formato compacto, para o site e o app
filtrarem por dia, mês, ano ou duração (pela data de entrega à CVM).

Uso:  python insiders.py [pasta_saida]
"""
import csv
import io
import json
import os
import re
import sys
import unicodedata
import urllib.request
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone

BASE = 'https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC'
QTD_LADO = 20          # empresas por lado (maiores compras e maiores vendas)
PRAZO_DIA = 10         # as empresas informam até o dia 10 do mês seguinte
MES_QUASE_COMPLETO = 0.9  # antes do prazo, o mês novo só entra com 90% das empresas do anterior
BRT = timezone(timedelta(hours=-3))

COMPRAS = {'compra a vista', 'compra', 'compra a termo'}
VENDAS = {'venda a vista', 'venda', 'venda a termo'}
CARGOS = {
    'controlador': ('Controlador', 'Controlling shareholder'),
    'conselho de administracao': ('Conselho de Administração', 'Board of directors'),
    'diretor': ('Diretoria', 'Executive officers'),
    'conselho fiscal': ('Conselho Fiscal', 'Fiscal council'),
    'orgao estatutario': ('Outros órgãos', 'Other bodies'),
}


def norm(s):
    s = unicodedata.normalize('NFD', (s or '').strip().lower())
    return ''.join(c for c in s if unicodedata.category(c) != 'Mn')


def baixar_zip(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'investtale-dados/1.0'})
    with urllib.request.urlopen(req, timeout=120) as r:
        return zipfile.ZipFile(io.BytesIO(r.read()))


def ler_csv(zf, nome):
    dados = zf.read(nome)
    try:
        texto = dados.decode('utf-8')
    except UnicodeDecodeError:
        texto = dados.decode('latin-1')
    return list(csv.DictReader(io.StringIO(texto), delimiter=';'))


def numero(v):
    try:
        return float((v or '').replace(',', '.'))
    except ValueError:
        return 0.0


def cargo_de(texto):
    t = norm(texto)
    for chave, nomes in CARGOS.items():
        if t.startswith(chave):
            return nomes
    return ('Outros', 'Others')


def carregar_tickers(ano):
    """CNPJ -> {'ON': 'XXXX3', 'PN': 'XXXX4', 'UNT': 'XXXX11'} pelo Formulário Cadastral."""
    tickers = defaultdict(dict)
    for a in (ano, ano - 1):
        try:
            zf = baixar_zip(f'{BASE}/FCA/DADOS/fca_cia_aberta_{a}.zip')
        except Exception:
            continue
        nome = next((n for n in zf.namelist() if 'valor_mobiliario' in n), None)
        if not nome:
            continue
        for r in ler_csv(zf, nome):
            cod = (r.get('Codigo_Negociacao') or '').strip().upper()
            if not cod or r.get('Data_Fim_Negociacao'):
                continue
            if not re.fullmatch(r'[A-Z][A-Z0-9]{3}\d{1,2}', cod):  # aceita B3SA3
                # o cadastro às vezes traz códigos inválidos ("000000", "N/A"): a empresa continua
                # contando como listada, mas sem código (o site mostra o nome)
                tickers[r['CNPJ_Companhia']].setdefault('_listada', '')
                continue
            vm = norm(r.get('Valor_Mobiliario'))
            tipo = 'ON' if 'ordinaria' in vm else 'PN' if 'preferencia' in vm else 'UNT' if 'unit' in vm else None
            if tipo and tipo not in tickers[r['CNPJ_Companhia']]:
                tickers[r['CNPJ_Companhia']][tipo] = cod
    for cnpj, cods in CORRECOES_TICKER.items():
        tickers[cnpj].update(cods)
    return tickers


# Códigos que o cadastro da CVM traz errados (conferir de vez em quando)
CORRECOES_TICKER = {
    '30.306.294/0001-45': {'UNT': 'BPAC11', 'ON': 'BPAC3', 'PN': 'BPAC5'},  # BTG Pactual: FCA traz "000000"
    '33.042.730/0001-04': {'ON': 'CSNA3'},   # CSN: FCA traz "4030"
    '61.189.288/0001-89': {'ON': 'AMAR3'},   # Marisa: FCA traz "022055"
    '51.928.174/0001-50': {'ON': 'PLAS3'},   # Plascar: FCA traz "B3"
    '30.540.991/0001-66': {'PN': 'HAGA4'},   # Haga: FCA traz "2"
    '59.693.110/0001-29': {'ON': 'OBTC3'},   # OranjeBTC: FCA traz "OBTC"
}


def main(saida):
    agora = datetime.now(BRT)
    hoje = agora.date()
    anos = [hoje.year, hoje.year - 1]  # o ano anterior também vai para o histórico

    docs, linhas = [], []
    for ano in anos:
        zf = baixar_zip(f'{BASE}/VLMO/DADOS/vlmo_cia_aberta_{ano}.zip')
        for nome in zf.namelist():
            if '_con_' in nome:
                linhas += ler_csv(zf, nome)
            elif nome.endswith('.csv'):
                docs += ler_csv(zf, nome)

    # Última versão de cada comunicado (empresa + mês de referência)
    ultima = {}
    for d in docs:
        chave = (d['CNPJ_Companhia'], d['Data_Referencia'])
        if chave not in ultima or int(d['Versao'] or 0) > int(ultima[chave]['Versao'] or 0):
            ultima[chave] = d

    # Movimentações de compra e venda de ações/units, por comunicado
    movs = defaultdict(list)
    for r in linhas:
        if norm(r.get('Tipo_Ativo')) not in ('acoes', 'units'):
            continue
        if norm(r.get('Tipo_Empresa')) not in ('companhia', ''):
            continue  # só ações da própria empresa (não de controladas/controladoras)
        tm = norm(r.get('Tipo_Movimentacao'))
        lado = 'compra' if tm in COMPRAS else 'venda' if tm in VENDAS else None
        if not lado:
            continue
        qtd = numero(r.get('Quantidade'))
        valor = numero(r.get('Volume')) or qtd * numero(r.get('Preco_Unitario'))
        if qtd <= 0 and valor <= 0:
            continue
        movs[(r['CNPJ_Companhia'], r['Data_Referencia'], r['Versao'])].append((lado, qtd, valor, r))

    tickers = carregar_tickers(hoje.year)
    def agregar(mes):
        """Soma por empresa os negócios do mês de referência (AAAA-MM), na última versão entregue."""
        empresas, informaram = {}, 0
        for (cnpj, ref), d in ultima.items():
            if ref[:7] != mes or not tickers.get(cnpj):
                continue  # só empresas com ações na bolsa
            informaram += 1
            for lado, qtd, valor, r in movs.get((cnpj, ref, d['Versao']), []):
                e = empresas.setdefault(cnpj, {
                    'cnpj': cnpj, 'empresa': d['Nome_Companhia'].strip(), 'mes_referencia': mes,
                    'entrega': (d.get('Data_Entrega') or '')[:10], 'link': d.get('Link_Download', ''),
                    'compra_valor': 0.0, 'compra_qtd': 0, 'venda_valor': 0.0, 'venda_qtd': 0,
                    'classes': defaultdict(float), 'cargos': {},
                })
                e[f'{lado}_valor'] += valor
                e[f'{lado}_qtd'] += int(qtd)
                e['classes'][norm(r.get('Caracteristica_Valor_Mobiliario')).upper()] += valor
                pt, en = cargo_de(r.get('Tipo_Cargo'))
                c = e['cargos'].setdefault(pt, {'cargo': pt, 'cargo_en': en, 'compra_valor': 0.0, 'compra_qtd': 0, 'venda_valor': 0.0, 'venda_qtd': 0})
                c[f'{lado}_valor'] += valor
                c[f'{lado}_qtd'] += int(qtd)
        return empresas, informaram

    # Mês mais recente já completo: passou o prazo de entrega, ou quase todas já informaram
    m1 = (hoje.replace(day=1) - timedelta(days=1)).strftime('%Y-%m')
    m2 = (datetime.strptime(m1, '%Y-%m').date() - timedelta(days=1)).strftime('%Y-%m')
    mes = m1
    empresas, informaram = agregar(m1)
    anteriores, inf_ant = agregar(m2)
    if not empresas or (informaram < MES_QUASE_COMPLETO * inf_ant
                        and (hoje.day <= PRAZO_DIA or informaram < inf_ant / 2)):
        mes, empresas, informaram = m2, anteriores, inf_ant

    lista = []
    for e in empresas.values():
        classes = e.pop('classes')
        e['ticker'] = ticker_de(tickers.get(e['cnpj'], {}), classes)
        cargos = sorted(e.pop('cargos').values(), key=lambda c: c['compra_valor'] + c['venda_valor'], reverse=True)
        for c in cargos:
            c['compra_valor'] = round(c['compra_valor'], 2)
            c['venda_valor'] = round(c['venda_valor'], 2)
        e['cargos'] = cargos
        e['compra_valor'] = round(e['compra_valor'], 2)
        e['venda_valor'] = round(e['venda_valor'], 2)
        e['total_valor'] = round(e['compra_valor'] + e['venda_valor'], 2)
        e['total_qtd'] = e['compra_qtd'] + e['venda_qtd']
        lista.append(e)
    lista.sort(key=lambda e: e['total_valor'], reverse=True)
    saldo = lambda e: e['compra_valor'] - e['venda_valor']
    # maiores compras e vendas pelo saldo (site) e pelo valor de cada lado (app)
    escolhidas = set()
    for chave in (saldo, lambda e: -saldo(e), lambda e: e['compra_valor'], lambda e: e['venda_valor']):
        escolhidas |= {e['cnpj'] for e in sorted(lista, key=chave, reverse=True)[:QTD_LADO] if chave(e) > 0}
    entregas = [e['entrega'] for e in lista if e['entrega']]
    desde = min(entregas, default=hoje.isoformat())

    resultado = {
        'gerado': agora.isoformat(timespec='minutes'),
        'mes': mes,                    # mês das negociações
        'informaram': informaram,      # empresas da bolsa que entregaram o comunicado do mês
        'com_negocio': len(lista),     # delas, quantas tiveram compra ou venda
        'desde': desde,
        'ate': max(entregas, default=hoje.isoformat()),
        'dias': (hoje - datetime.strptime(desde, '%Y-%m-%d').date()).days,
        'fonte': 'CVM - Dados Abertos (Valores Mobiliários Negociados e Detidos, art. 11 da Resolução CVM 44)',
        'empresas': [e for e in lista if e['cnpj'] in escolhidas],
    }
    os.makedirs(saida, exist_ok=True)
    destino = os.path.join(saida, 'insiders.json')
    with open(destino, 'w', encoding='utf-8') as f:
        json.dump(resultado, f, ensure_ascii=False, indent=1)
    print(f'{destino}: {mes}: {informaram} empresas informaram, {len(lista)} com compra ou venda, {len(escolhidas)} no arquivo; top: ' +
          ', '.join(f"{e['ticker'] or e['empresa']} R$ {e['total_valor']:,.0f}" for e in lista[:5]))

    historico(saida, agora, ultima, movs, tickers)


# ---------- histórico compacto ----------
LINK_BASE = ('https://www.rad.cvm.gov.br/ENET/frmDownloadDocumento.aspx?Tela=ext&descTipo=IPE'
             '&CodigoInstituicao=1&numProtocolo={p}&numSequencia={s}&numVersao={v}')


def link_curto(link):
    """Guarda só protocolo,sequência,versão quando o link segue o padrão da CVM."""
    m = re.search(r'numProtocolo=(\d+)&numSequencia=(\d+)&numVersao=(\d+)', link or '')
    if m and link == LINK_BASE.format(p=m.group(1), s=m.group(2), v=m.group(3)):
        return ','.join(m.groups())
    return link or ''


def ticker_de(tk, classes):
    principal = max(classes, key=classes.get) if classes else 'ON'
    tipo = 'UNT' if 'UNIT' in principal or principal == 'UNT' else 'PN' if principal.startswith('PN') else 'ON'
    return tk.get(tipo) or tk.get('ON') or tk.get('PN') or tk.get('UNT') or ''


def historico(saida, agora, ultima, movs, tickers):
    desde = f'{agora.year - 1}-01-01'
    nomes_cargo = [nomes for nomes in CARGOS.values()] + [('Outros', 'Others')]
    idx_cargo = {pt: i for i, (pt, en) in enumerate(nomes_cargo)}
    itens = []
    for (cnpj, ref), d in ultima.items():
        entrega = d.get('Data_Entrega') or ''
        if entrega < desde or not tickers.get(cnpj):
            continue
        # ignora reenvios de meses antigos: o mês da negociação tem de ser até ~4 meses antes da entrega
        ent = datetime.strptime(entrega[:10], '%Y-%m-%d').date()
        if ref[:10] < (ent.replace(day=1) - timedelta(days=95)).replace(day=1).isoformat():
            continue
        lista = movs.get((cnpj, ref, d['Versao']), [])
        if not lista:
            continue
        tot = {'compra_valor': 0.0, 'compra_qtd': 0, 'venda_valor': 0.0, 'venda_qtd': 0}
        cargos, classes = {}, defaultdict(float)
        for lado, qtd, valor, r in lista:
            tot[f'{lado}_valor'] += valor
            tot[f'{lado}_qtd'] += int(qtd)
            classes[norm(r.get('Caracteristica_Valor_Mobiliario')).upper()] += valor
            pt, _ = cargo_de(r.get('Tipo_Cargo'))
            c = cargos.setdefault(pt, [idx_cargo[pt], 0.0, 0, 0.0, 0])
            if lado == 'compra':
                c[1] += valor; c[2] += int(qtd)
            else:
                c[3] += valor; c[4] += int(qtd)
        itens.append({
            'd': entrega[:10],
            'r': ref[:7],
            'e': d['Nome_Companhia'].strip(),
            't': ticker_de(tickers[cnpj], classes),
            'l': link_curto(d.get('Link_Download', '')),
            'v': [round(tot['compra_valor'], 2), tot['compra_qtd'], round(tot['venda_valor'], 2), tot['venda_qtd']],
            'g': [[c[0], round(c[1], 2), c[2], round(c[3], 2), c[4]]
                  for c in sorted(cargos.values(), key=lambda c: c[1] + c[3], reverse=True)],
        })
    itens.sort(key=lambda i: i['d'], reverse=True)
    resultado = {
        'gerado': agora.isoformat(timespec='minutes'),
        'desde': min((i['d'] for i in itens), default=desde),  # 1ª entrega que existe de fato
        'ate': agora.date().isoformat(),
        'fonte': 'CVM - Dados Abertos (Valores Mobiliários Negociados e Detidos, art. 11 da Resolução CVM 44)',
        'link_base': LINK_BASE,
        'cargos': [list(n) for n in nomes_cargo],
        'campos': 'd=entrega, r=mês ref., e=empresa, t=ticker, l=link (protocolo,sequência,versão), '
                  'v=[compra R$, compra qtd, venda R$, venda qtd], g=[[cargo, compra R$, compra qtd, venda R$, venda qtd]]',
        'itens': itens,
    }
    destino = os.path.join(saida, 'insiders-historico.json')
    with open(destino, 'w', encoding='utf-8') as f:
        json.dump(resultado, f, ensure_ascii=False, separators=(',', ':'))
    print(f'{destino}: {len(itens)} comunicados desde {desde} ({os.path.getsize(destino) / 1024:,.0f} KB)')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'dados')

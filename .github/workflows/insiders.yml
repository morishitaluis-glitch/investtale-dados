"""Movimentações de insiders (art. 11 da Resolução CVM 44, antigo formulário da Instrução 358).

Baixa os dados abertos da CVM, pega os comunicados entregues nos últimos 5 dias
(ampliando o período se houver menos de 5 empresas com compras/vendas) e gera
dados/insiders.json com as maiores movimentações: valor, quantidade e quem negociou
(controlador, conselho, diretoria...). Só usa a biblioteca padrão do Python.

Uso:  python insiders.py [pasta_saida]
"""
import csv
import io
import json
import os
import sys
import unicodedata
import urllib.request
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta, timezone

BASE = 'https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC'
DIAS_INICIAIS = 5
MINIMO_EMPRESAS = 5
DIAS_MAXIMOS = 60
QTD_SAIDA = 10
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
            vm = norm(r.get('Valor_Mobiliario'))
            tipo = 'ON' if 'ordinaria' in vm else 'PN' if 'preferencia' in vm else 'UNT' if 'unit' in vm else None
            if tipo and tipo not in tickers[r['CNPJ_Companhia']]:
                tickers[r['CNPJ_Companhia']][tipo] = cod
    return tickers


def main(saida):
    agora = datetime.now(BRT)
    hoje = agora.date()
    anos = [hoje.year] + ([hoje.year - 1] if hoje.month <= 2 else [])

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
    ref_minima = (hoje.replace(day=1) - timedelta(days=95)).replace(day=1).isoformat()

    def agregar(desde):
        empresas = {}
        for (cnpj, ref), d in ultima.items():
            entrega = d.get('Data_Entrega') or ''
            if entrega < desde.isoformat():
                continue
            if ref < ref_minima or not tickers.get(cnpj):
                continue  # ignora reenvios de meses antigos e empresas sem ações na bolsa
            for lado, qtd, valor, r in movs.get((cnpj, ref, d['Versao']), []):
                e = empresas.setdefault(cnpj, {
                    'cnpj': cnpj, 'empresa': d['Nome_Companhia'].strip(), 'mes_referencia': ref[:7],
                    'entrega': entrega, 'link': d.get('Link_Download', ''),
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
                if entrega > e['entrega']:
                    e['entrega'], e['link'] = entrega, d.get('Link_Download', '')
        return empresas

    dias = DIAS_INICIAIS
    while True:
        desde = hoje - timedelta(days=dias)
        empresas = agregar(desde)
        if len(empresas) >= MINIMO_EMPRESAS or dias >= DIAS_MAXIMOS:
            break
        dias += 5

    lista = []
    for e in empresas.values():
        classes = e.pop('classes')
        principal = max(classes, key=classes.get) if classes else 'ON'
        tipo = 'UNT' if 'UNIT' in principal or principal == 'UNT' else 'PN' if principal.startswith('PN') else 'ON'
        t = tickers.get(e['cnpj'], {})
        e['ticker'] = t.get(tipo) or t.get('ON') or t.get('PN') or t.get('UNT') or ''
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

    resultado = {
        'gerado': agora.isoformat(timespec='minutes'),
        'desde': (hoje - timedelta(days=dias)).isoformat(),
        'ate': hoje.isoformat(),
        'dias': dias,
        'fonte': 'CVM - Dados Abertos (Valores Mobiliários Negociados e Detidos, art. 11 da Resolução CVM 44)',
        'empresas': lista[:QTD_SAIDA],
    }
    os.makedirs(saida, exist_ok=True)
    destino = os.path.join(saida, 'insiders.json')
    with open(destino, 'w', encoding='utf-8') as f:
        json.dump(resultado, f, ensure_ascii=False, indent=1)
    print(f'{destino}: {len(lista)} empresas no período de {dias} dias; top: ' +
          ', '.join(f"{e['ticker'] or e['empresa']} R$ {e['total_valor']:,.0f}" for e in lista[:5]))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'dados')

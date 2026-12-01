"""Radar de comunicados: fatos relevantes, comunicados ao mercado e avisos aos acionistas (CVM).

Baixa os dados abertos da CVM (documentos IPE, atualizados uma vez por dia), fica só com as
empresas que têm ações na bolsa, classifica cada documento (fato relevante, dividendos, recompra,
participação relevante, evento corporativo, resposta à CVM/B3...) e gera dados/comunicados.json
com os últimos dias. Só título (assunto), empresa, data e link para o documento oficial.
Só usa a biblioteca padrão do Python.

Uso:  python comunicados.py [pasta_saida]
"""
import json
import os
import re
import sys
from datetime import datetime, timedelta

from insiders import BASE, BRT, baixar_zip, carregar_tickers, ler_csv, norm

DIAS = 10           # período mostrado
MAX_ITENS = 400

TICKER = re.compile(r'^[A-Z]{4}(3|4|5|6|7|8|11)$')
CATEGORIAS = {'fato relevante', 'comunicado ao mercado', 'aviso aos acionistas'}

# (tipo, regex no assunto/tipo normalizados) - a primeira que bater vale
REGRAS = [
    ('dividendos', r'dividend|juros sobre (o )?capital|\bjcp\b|provento|rendimento|remuneracao aos acionistas'),
    ('recompra', r'recompra|aquisicao de acoes de (sua )?propria emissao|acoes em tesouraria'),
    ('evento', r'desdobramento|grupamento|bonificacao|incorporacao|cisao|fusao|subscricao|aumento de capital'
               r'|oferta publica|\bopa\b|follow.?on|reorganizacao societaria|resgate|conversao de acoes'),
    ('resultado', r'resultado|release|earnings|\d t\d\d|\dt\d\d|demonstracoes financeiras|\bitr\b|teleconferencia|conference call'),
    ('guidance', r'projec|guidance|estimativa'),
]
ROTULOS = {
    'fato': ('Fato relevante', 'Material fact'),
    'participacao': ('Participação relevante', 'Major shareholding'),
    'dividendos': ('Dividendos / JCP', 'Dividends'),
    'recompra': ('Recompra', 'Buyback'),
    'evento': ('Evento corporativo', 'Corporate event'),
    'resultado': ('Resultados', 'Earnings'),
    'guidance': ('Projeções', 'Guidance'),
    'cvm': ('Resposta à CVM/B3', 'Reply to CVM/B3'),
    'apresentacao': ('Apresentação', 'Presentation'),
    'aviso': ('Aviso aos acionistas', 'Shareholder notice'),
    'comunicado': ('Comunicado', 'Announcement'),
}


def classificar(cat, tipo, assunto):
    t, a = norm(tipo), norm(assunto)
    if 'participacao acionaria' in t:
        return 'participacao'
    if 'questionamentos da cvm' in t:
        return 'cvm'
    texto = a + ' ' + t
    divida = re.search(r'debenture|nota comercial|\bcri\b|\bcra\b', texto)
    for nome, rx in REGRAS:
        if divida and nome in ('recompra', 'evento'):
            continue  # recompra/resgate de dívida não é recompra de ações nem evento societário
        if re.search(rx, texto):
            return nome if cat != 'fato relevante' or nome in ('dividendos', 'recompra') else 'fato'
    if cat == 'fato relevante':
        return 'fato'
    if 'apresentac' in t:
        return 'apresentacao'
    if cat == 'aviso aos acionistas':
        return 'aviso'
    return 'comunicado'


def main(saida):
    agora = datetime.now(BRT)
    hoje = agora.date()
    desde = (hoje - timedelta(days=DIAS)).isoformat()
    anos = [hoje.year] + ([hoje.year - 1] if hoje.month == 1 and hoje.day <= DIAS + 1 else [])

    linhas = []
    for ano in anos:
        zf = baixar_zip(f'{BASE}/IPE/DADOS/ipe_cia_aberta_{ano}.zip')
        for nome in zf.namelist():
            if nome.endswith('.csv'):
                linhas += ler_csv(zf, nome)

    tickers = carregar_tickers(hoje.year)

    # só a última versão de cada documento (mesma empresa, data, categoria e assunto)
    docs = {}
    for r in linhas:
        cat = norm(r.get('Categoria'))
        entrega = (r.get('Data_Entrega') or '')[:10]
        if cat not in CATEGORIAS or entrega < desde:
            continue
        cnpj = r.get('CNPJ_Companhia', '')
        t = {k: v for k, v in tickers.get(cnpj, {}).items() if TICKER.match(v)}
        if not t:
            continue  # empresa sem ações negociadas na bolsa
        assunto = (r.get('Assunto') or '').strip() or (r.get('Tipo') or '').strip() or r.get('Categoria', '').strip()
        assunto = re.sub(r'\s*\|\|\s*', ' · ', assunto).strip(' ·')
        chave = (cnpj, entrega, cat, norm(assunto))
        versao = int(r.get('Versao') or 0)
        if chave in docs and docs[chave]['_v'] >= versao:
            continue
        tipo = classificar(cat, r.get('Tipo'), assunto)
        pt, en = ROTULOS[tipo]
        if tipo == 'participacao' and 'participacao acionaria' in norm(assunto):
            assunto = 'Acionista informou compra ou venda de participação relevante (5%, 10%, 15%...)'
        docs[chave] = {
            '_v': versao,
            'data': entrega,
            'empresa': r.get('Nome_Companhia', '').strip(),
            'ticker': t.get('ON') or t.get('PN') or t.get('UNT') or '',
            'tickers': sorted(set(t.values())),
            'tipo': tipo, 'rotulo': pt, 'rotulo_en': en,
            'assunto': assunto,
            'link': r.get('Link_Download', ''),
            'reapresentacao': versao > 1,
        }

    lista = sorted(docs.values(), key=lambda d: (d['data'], d['tipo'] == 'fato', d['empresa']), reverse=True)
    for d in lista:
        d.pop('_v')
    lista = lista[:MAX_ITENS]

    contagem = {}
    for d in lista:
        contagem[d['tipo']] = contagem.get(d['tipo'], 0) + 1

    resultado = {
        'gerado': agora.isoformat(timespec='minutes'),
        'ultimo_dia': lista[0]['data'] if lista else None,
        'desde': desde,
        'fonte': 'CVM - Dados Abertos (Documentos IPE: fatos relevantes, comunicados e avisos aos acionistas)',
        'contagem': contagem,
        'itens': lista,
    }
    os.makedirs(saida, exist_ok=True)
    destino = os.path.join(saida, 'comunicados.json')
    with open(destino, 'w', encoding='utf-8') as f:
        json.dump(resultado, f, ensure_ascii=False, indent=1)
    print(f'{destino}: {len(lista)} documentos desde {desde}; último dia {resultado["ultimo_dia"]}; {contagem}')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'dados')

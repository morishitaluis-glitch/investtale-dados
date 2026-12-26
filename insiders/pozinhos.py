"""Pozinhos que mais renderam: opções da B3 compradas a até R$ 0,05 que mais se valorizaram.

Fonte: série histórica oficial da B3 (COTAHIST), com todos os negócios do dia de cada papel.
Para cada opção (call ou put de ações, units e ETFs) e cada mês desde 2010:
  - compra: fechamento de um dia daquele mês a até R$ 0,05, com pelo menos MIN_NEG_COMPRA negócios;
  - venda:  o maior fechamento nos pregões seguintes, até o vencimento, com pelo menos
            MIN_NEG_VENDA negócios (evita um negócio isolado distorcido);
  - também guarda o último preço negociado antes do vencimento (quem segurou até o fim).
Fica a melhor entrada de cada opção no mês e o ranking das TOP maiores multiplicações,
por mês e por ano. Gera dados/pozinhos.json. Só usa a biblioteca padrão do Python.

Uso:
  python pozinhos.py dados             atualiza: refaz o ano anterior e o atual, mantém o resto
  python pozinhos.py dados --completo  refaz tudo desde ANO_INICIAL
  --cache PASTA                        guarda/reaproveita os ZIPs baixados (anos fechados)
"""
import io
import json
import os
import sys
import urllib.request
import zipfile
from datetime import datetime, timedelta, timezone

URL = 'https://bvmf.bmfbovespa.com.br/InstDados/SerHist/COTAHIST_A{}.ZIP'
ANO_INICIAL = 2010
TETO = 0.05            # preço máximo de compra (R$) para ser "pozinho"
PISO = 0.01
MIN_NEG_COMPRA = 10    # negócios no dia da compra
MIN_NEG_VENDA = 5      # negócios no dia da venda
TOP = 5
BRT = timezone(timedelta(hours=-3))
TIPOS = {'070': 'C', '080': 'P'}   # opções de compra (call) e de venda (put) no mercado à vista


def baixar(ano, cache=None):
    nome = f'COTAHIST_A{ano}.ZIP'
    atual = ano >= datetime.now(BRT).year
    if cache:
        caminho = os.path.join(cache, nome)
        if os.path.exists(caminho) and not atual:
            with open(caminho, 'rb') as f:
                return f.read()
    req = urllib.request.Request(URL.format(ano), headers={'User-Agent': 'Mozilla/5.0 (investtale-dados)'})
    print(f'baixando {nome}...', flush=True)
    with urllib.request.urlopen(req, timeout=600) as r:
        dados = r.read()
    if cache:
        os.makedirs(cache, exist_ok=True)
        with open(os.path.join(cache, nome), 'wb') as f:
            f.write(dados)
    return dados


def ler_opcoes(ano, cache=None, nomes=None):
    """Gera (chave, info, data, fechamento, negocios) das opções de um ano.
    Em nomes guarda o nome da empresa de cada raiz de código (PETR -> PETROBRAS), tirado das ações."""
    with zipfile.ZipFile(io.BytesIO(baixar(ano, cache))) as z:
        with z.open(z.namelist()[0]) as f:
            for bruto in io.TextIOWrapper(f, encoding='latin-1'):
                if bruto[:2] != '01':
                    continue
                tipo = TIPOS.get(bruto[24:27])
                if not tipo:
                    if nomes is not None and bruto[24:27] == '010' and bruto[10:12] in ('02', '12', '14'):
                        nomes[bruto[12:16]] = bruto[27:39].strip()
                    continue
                fator = int(bruto[210:217] or 1) or 1
                fech = int(bruto[108:121]) / 100 / fator
                codigo = bruto[12:24].strip()
                venc = bruto[202:210]
                data = bruto[2:10]
                chave = (codigo, venc)
                info = (tipo, bruto[27:39].strip(), int(bruto[188:201]) / 100 / fator)
                yield chave, info, data, fech, int(bruto[147:152])


def iso(d):
    return f'{d[:4]}-{d[4:6]}-{d[6:]}'


def avaliar(chave, info, serie, meses, anos):
    """Melhor entrada de pozinho por mês (e por ano) de uma opção já completa."""
    serie.sort()
    codigo, venc = chave
    tipo, nome, strike = info
    d_ult, p_ult, _ = serie[-1]
    melhor_fut = None          # (preço, data) do maior fechamento DEPOIS do dia
    por_mes = {}
    for i in range(len(serie) - 1, -1, -1):
        d, p, n = serie[i]
        if melhor_fut and PISO <= p <= TETO and n >= MIN_NEG_COMPRA and p > 0:
            mult = melhor_fut[0] / p
            if mult > 1:
                mes = d[:6]
                atual = por_mes.get(mes)
                if not atual or mult >= atual[0]:
                    por_mes[mes] = (mult, d, p, melhor_fut[1], melhor_fut[0])
        if n >= MIN_NEG_VENDA and (not melhor_fut or p >= melhor_fut[0]):
            melhor_fut = (p, d)
    for mes, (mult, d, p, dv, pv) in por_mes.items():
        item = {'c': codigo, 'r': codigo[:4], 't': tipo, 'a': nome, 'k': round(strike, 2), 'v': iso(venc),
                'de': iso(d), 'pe': round(p, 2), 'dv': iso(dv), 'pv': round(pv, 2),
                'du': iso(d_ult), 'pu': round(p_ult, 2), 'x': round(mult, 1)}
        chave_mes = f'{mes[:4]}-{mes[4:]}'
        meses.setdefault(chave_mes, []).append(item)
        ano = mes[:4]
        lista = anos.setdefault(ano, {})
        if codigo + venc not in lista or item['x'] > lista[codigo + venc]['x']:
            lista[codigo + venc] = item


def processar(ano_ini, ano_fim, cache=None):
    meses, anos_tmp, nomes = {}, {}, {}
    abertas = {}           # chave -> [info, serie]
    ultimo = ''
    for ano in range(ano_ini, ano_fim + 1):
        for chave, info, data, fech, neg in ler_opcoes(ano, cache, nomes):
            reg = abertas.get(chave)
            if reg is None:
                reg = abertas[chave] = [info, []]
            reg[1].append((data, fech, neg))
            if data > ultimo:
                ultimo = data
        # fecha as que já venceram até o último pregão lido
        for chave in [k for k in abertas if k[1] <= ultimo]:
            info, serie = abertas.pop(chave)
            avaliar(chave, info, serie, meses, anos_tmp)
        print(f'{ano}: ok ({len(abertas)} opções ainda abertas)', flush=True)
    for chave, (info, serie) in abertas.items():      # ainda não venceram: pico até agora
        avaliar(chave, info, serie, meses, anos_tmp)
    def top(itens):
        """As TOP maiores, uma por ativo (senão um único evento, como a queda de março de 2020,
        enche o ranking com séries vizinhas da mesma ação)."""
        saida, vistos = [], set()
        for i in sorted(itens, key=lambda i: (-i['x'], i['de'])):
            if i['r'] in vistos:
                continue
            vistos.add(i['r'])
            saida.append(dict(i, a=nomes.get(i['r'], i['a'])))
            if len(saida) == TOP:
                break
        return saida
    meses = {m: top(v) for m, v in meses.items()}
    anos = {a: top(v.values()) for a, v in anos_tmp.items()}
    return meses, anos, iso(ultimo) if ultimo else None


def main():
    args = sys.argv[1:]
    pasta = next((a for a in args if not a.startswith('--')), 'dados')
    cache = args[args.index('--cache') + 1] if '--cache' in args else None
    if cache == pasta:
        pasta = 'dados'
    completo = '--completo' in args
    saida = os.path.join(pasta, 'pozinhos.json')
    hoje = datetime.now(BRT)
    antigo = {}
    if not completo and os.path.exists(saida):
        with open(saida, encoding='utf-8') as f:
            antigo = json.load(f)
    ano_ini = ANO_INICIAL if completo or not antigo else hoje.year - 1
    meses, anos, ultimo = processar(ano_ini, hoje.year, cache)
    corte = str(ano_ini)
    meses_fim = {m: v for m, v in antigo.get('meses', {}).items() if m[:4] < corte}
    meses_fim.update(meses)
    anos_fim = {a: v for a, v in antigo.get('anos', {}).items() if a < corte}
    anos_fim.update(anos)
    out = {
        'atualizado': hoje.strftime('%Y-%m-%d %H:%M'),
        'ultimo_pregao': ultimo,
        'regras': {'teto': TETO, 'min_neg_compra': MIN_NEG_COMPRA, 'min_neg_venda': MIN_NEG_VENDA},
        'meses': dict(sorted(meses_fim.items())),
        'anos': dict(sorted(anos_fim.items())),
    }
    os.makedirs(pasta, exist_ok=True)
    with open(saida, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False, separators=(',', ':'))
    print(f'{saida}: {len(out["meses"])} meses, {len(out["anos"])} anos, último pregão {ultimo}')


if __name__ == '__main__':
    main()

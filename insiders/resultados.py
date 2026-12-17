# -*- coding: utf-8 -*-
"""Gera dados/resultados/*.json (lucro ou prejuízo por trimestre e por ano) a partir dos
dados abertos da CVM (DFP = anual, ITR = trimestral, FCA = códigos de negociação).
Roda todo dia no GitHub Actions (repositório investtale-dados, .github/workflows/resultados.yml).

Uso:
    python resultados.py dados            # incremental: baixa só o ano atual e o anterior e junta
                                          # com os arquivos que já existem em dados/resultados
    python resultados.py dados --completo # refaz tudo desde 2011 (~1 GB de downloads)

Saída:
    dados/resultados/indice.json      [[ticker, cd_cvm, nome], ...]  (para a busca da página)
    dados/resultados/<cd_cvm>.json    {n, t, fin, q: [...], a: [...]}
Valores em R$ mil. Cada linha de q/a: [fim(AAAA-MM-DD), receita, lucro_bruto, ebit, lucro_liquido,
patrimonio_liquido, acoes]
(lucro líquido e patrimônio líquido = parte dos acionistas da empresa controladora quando a CVM separa;
senão o consolidado. Patrimônio = saldo do balanço na data "fim". acoes = quantidade de ações em
circulação (total menos tesouraria) na mesma data, em unidades; a CVM só publica isso desde 2020.)
"""
import csv, io, json, os, re, sys, unicodedata, urllib.request, zipfile
from collections import defaultdict
from datetime import date

AQUI = os.path.dirname(os.path.abspath(__file__))
ARGS = [a for a in sys.argv[1:] if not a.startswith('--')]
SAIDA = os.path.join(ARGS[0] if ARGS else os.path.join(AQUI, 'dados'), 'resultados')
CACHE = os.environ.get('CVM_CACHE') or os.path.join(AQUI, 'cvm-cache')
URL = 'https://dados.cvm.gov.br/dados/CIA_ABERTA/DOC/{T}/DADOS/{t}_cia_aberta_{a}.zip'
ANO0 = 2011
HOJE = date.today()
COMPLETO = '--completo' in sys.argv or not os.path.exists(os.path.join(SAIDA, 'indice.json'))
ANOS = list(range(ANO0 if COMPLETO else HOJE.year - 1, HOJE.year + 1))

csv.field_size_limit(10**8)
LPA = {}  # (cd, ini, fim) -> lucro básico por ação (R$), para conferir a escala da quantidade de ações

# O cadastro da CVM (FCA) traz código de negociação errado para algumas empresas ("000000", o próprio
# código CVM...). Quando a empresa não tem nenhum código válido lá, vale esta lista (por código CVM).
CORRECOES = {
    22616: ['BPAC11', 'BPAC3', 'BPAC5'],  # BTG Pactual
    25585: ['CMIN3'],                     # CSN Mineração
    22055: ['AMAR3'],                     # Marisa
    13471: ['PLAS3'],                     # Plascar
    13854: ['MAPT3', 'MAPT4'],            # Cemepe
}
TICKER = re.compile(r'[A-Z][A-Z0-9]{2}[A-Z]\d{1,2}')


def sem_acento(s):
    return ''.join(c for c in unicodedata.normalize('NFD', s) if unicodedata.category(c) != 'Mn').lower()


def baixar(tipo, ano, forcar=False):
    os.makedirs(CACHE, exist_ok=True)
    arq = os.path.join(CACHE, f'{tipo.lower()}_{ano}.zip')
    if os.path.exists(arq) and os.path.getsize(arq) > 0 and not forcar:
        return arq
    try:
        req = urllib.request.Request(URL.format(T=tipo, t=tipo.lower(), a=ano), headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=300) as r, open(arq + '.tmp', 'wb') as f:
            f.write(r.read())
        os.replace(arq + '.tmp', arq)
        print('baixado', os.path.basename(arq))
        return arq
    except Exception as e:  # ano ainda sem arquivo
        print('sem arquivo', tipo, ano, e)
        return None


def linhas(zipf, nome):
    with zipfile.ZipFile(zipf) as z:
        if nome not in z.namelist():
            return
        with z.open(nome) as f:
            yield from csv.DictReader(io.TextIOWrapper(f, encoding='latin-1'), delimiter=';')


def num(s):
    try:
        return float(s)
    except ValueError:
        return None


def ler_dre(zipf, tipo, ano):
    """Devolve {(cnpj, cd, versao_doc): {...}} só com as contas que interessam, exercício ÚLTIMO."""
    # dados[(cd, dt_refer)][balanco][versao][(ini, fim)][conta] = valor
    out = defaultdict(lambda: defaultdict(dict))
    meta = {}
    for bal in ('con', 'ind'):
        nome = f'{tipo.lower()}_cia_aberta_DRE_{bal}_{ano}.csv'
        for r in linhas(zipf, nome):
            if r['ORDEM_EXERC'] != 'ÚLTIMO':
                continue
            cod = r['CD_CONTA']
            nivel = cod.count('.')
            if cod.startswith('3.99.01.') and nivel == 3:  # lucro básico por ação: sempre em reais
                v = num(r['VL_CONTA'])
                if v:
                    k = (int(r['CD_CVM']), r['DT_INI_EXERC'], r['DT_FIM_EXERC'])
                    LPA[k] = max(LPA.get(k, 0), abs(v))
                continue
            if nivel > 2 or not cod.startswith('3.'):
                continue
            v = num(r['VL_CONTA'])
            if v is None:
                continue
            if r['ESCALA_MOEDA'].upper().startswith('UNID'):
                v /= 1000.0
            cd = int(r['CD_CVM'])
            meta[cd] = (r['DENOM_CIA'], r['CNPJ_CIA'])
            chave = (cd, r['DT_REFER'], bal)
            per = (r['DT_INI_EXERC'], r['DT_FIM_EXERC'])
            ver = int(r['VERSAO'] or 0)
            out[chave][ver].setdefault(per, []).append((cod, sem_acento(r['DS_CONTA']), v))
    return out, meta


def extrair(contas):
    """De uma lista de (cod, descricao, valor) do mesmo período, tira receita, bruto, ebit, lucro."""
    n1 = {c: (d, v) for c, d, v in contas if c.count('.') == 1}
    n2 = {c: (d, v) for c, d, v in contas if c.count('.') == 2}
    rec = n1.get('3.01', (None, None))[1]
    bruto = None
    if '3.03' in n1 and 'bruto' in n1['3.03'][0]:
        bruto = n1['3.03'][1]
    ebit = None
    for c, (d, v) in n1.items():
        if 'antes do resultado financeiro' in d:
            ebit = v
    # lucro líquido: a última conta de nível 1 (antes de 3.99) com "lucro"/"prejuizo" e "periodo"/"exercicio"
    ll_cod = None
    for c in sorted((c for c in n1 if c != '3.99'), key=lambda c: int(c.split('.')[1])):
        d = n1[c][0]
        if ('lucro' in d or 'prejuizo' in d or 'resultado liquido' in d) and ('periodo' in d or 'exercicio' in d) \
                and 'descontinuad' not in d and 'continuad' not in d and 'antes' not in d:
            ll_cod = c
    if ll_cod is None:
        return None
    ll = n1[ll_cod][1]
    ctrl = n2.get(ll_cod + '.01')
    if ctrl and 'controladora' in ctrl[0] and not (ctrl[1] == 0 and ll != 0):
        ll = ctrl[1]
    return [rec, bruto, ebit, ll]


def ler_pl(zipf, tipo, ano):
    """Patrimônio líquido da controladora no fim de cada documento: {cd: {fim: (dt_refer, valor)}}."""
    # docs[(cd, ref)][bal][versao] = [(cod, desc, valor)]
    docs = defaultdict(lambda: defaultdict(lambda: defaultdict(list)))
    for bal in ('con', 'ind'):
        for r in linhas(zipf, f'{tipo.lower()}_cia_aberta_BPP_{bal}_{ano}.csv'):
            cod = r['CD_CONTA']
            if r['ORDEM_EXERC'] != 'ÚLTIMO' or not cod.startswith('2.') or cod.count('.') > 2:
                continue
            v = num(r['VL_CONTA'])
            if v is None:
                continue
            if r['ESCALA_MOEDA'].upper().startswith('UNID'):
                v /= 1000.0
            docs[(int(r['CD_CVM']), r['DT_REFER'])][bal][int(r['VERSAO'] or 0)].append((cod, sem_acento(r['DS_CONTA']), v))
    out = defaultdict(dict)
    for (cd, ref), bals in docs.items():
        for bal in ('con', 'ind'):
            if bal not in bals:
                continue
            contas = bals[bal][max(bals[bal])]
            tot = [(c, v) for c, d, v in contas if c.count('.') == 1 and 'patrimonio liquido' in d]
            if not tot:
                continue
            pc, pl = tot[0]
            filhos = [(d, v) for c, d, v in contas if c.startswith(pc + '.') and c.count('.') == 2]
            ctrl = [v for d, v in filhos if 'controlador' in d and 'nao controlador' not in d]
            nao = [v for d, v in filhos if 'nao controlador' in d]
            if bal == 'con' and ctrl:
                pl = ctrl[0]
            elif bal == 'con' and nao:
                pl -= nao[0]
            if pl:
                out[cd][ref] = (ref, pl)
                break
    return out


def ler_acoes(zipf, tipo, ano):
    """Ações em circulação (total - tesouraria) por documento: {(cnpj, dt_refer): qtd}."""
    out, ver = {}, {}
    for r in linhas(zipf, f'{tipo.lower()}_cia_aberta_composicao_capital_{ano}.csv'):
        tot, tes = num(r['QT_ACAO_TOTAL_CAP_INTEGR'] or ''), num(r['QT_ACAO_TOTAL_TESOURO'] or '0') or 0
        k, v = (r['CNPJ_CIA'], r['DT_REFER']), int(r['VERSAO'] or 0)
        if tot and tot > tes and v >= ver.get(k, -1):
            out[k], ver[k] = int(tot - tes), v
    return out


def dias(ini, fim):
    a = date.fromisoformat(ini); b = date.fromisoformat(fim)
    return (b - a).days


def mes_antes(fim, n):
    d = date.fromisoformat(fim)
    m = d.month - n; y = d.year
    while m <= 0:
        m += 12; y -= 1
    return (y, m)


def main():
    forcar = True  # a CVM atualiza os arquivos dos anos recentes todo dia
    print('modo', 'completo' if COMPLETO else 'incremental', ANOS[0], '-', ANOS[-1])
    # períodos[cd] = {(ini, fim): [valores]}, guardando o documento mais novo para cada período
    periodos = defaultdict(dict)
    fonte_ref = defaultdict(dict)  # cd -> (ini,fim) -> dt_refer usada (prefere a mais recente)
    financeira = {}
    nomes = {}
    patrimonio = defaultdict(dict)  # cd -> fim -> (dt_refer, PL)
    acoes = {}                      # (cnpj, fim) -> ações em circulação
    for ano in ANOS:
        recente = ano >= HOJE.year - 1
        for tipo in ('ITR', 'DFP'):
            z = baixar(tipo, ano, forcar and recente)
            if not z:
                continue
            for cd, pf in ler_pl(z, tipo, ano).items():
                for fim, (ref, v) in pf.items():
                    if fim not in patrimonio[cd] or ref >= patrimonio[cd][fim][0]:
                        patrimonio[cd][fim] = (ref, v)
            acoes.update(ler_acoes(z, tipo, ano))
            dados, meta = ler_dre(z, tipo, ano)
            for cd, (nome, cnpj) in meta.items():
                nomes[cd] = (nome, cnpj)
            docs = defaultdict(dict)  # (cd, dt_refer) -> bal -> periodos da última versão
            for (cd, ref, bal), versoes in dados.items():
                docs[(cd, ref)][bal] = versoes[max(versoes)]
            for (cd, ref), bals in docs.items():
                pers = bals.get('con') or bals.get('ind')
                for (ini, fim), contas in pers.items():
                    if not ini or not fim:
                        continue
                    vals = extrair(contas)
                    if vals is None:
                        continue
                    if any(d.startswith('resultado bruto') and 'intermediacao' in d for c, d, v in contas if c == '3.03'):
                        financeira[cd] = True
                    antes = fonte_ref[cd].get((ini, fim))
                    if antes is None or ref >= antes:
                        periodos[cd][(ini, fim)] = vals
                        fonte_ref[cd][(ini, fim)] = ref

    # códigos de negociação (FCA): o arquivo mais novo de cada empresa vale
    tickers = {}
    for ano in reversed(ANOS):
        z = baixar('FCA', ano, forcar and ano >= HOJE.year - 1)
        if not z:
            continue
        por_cnpj = defaultdict(set)
        for r in linhas(z, f'fca_cia_aberta_valor_mobiliario_{ano}.csv'):
            cod = (r.get('Codigo_Negociacao') or '').strip().upper()
            if r.get('Mercado') not in ('Bolsa', '') or not TICKER.fullmatch(cod):
                continue
            if r.get('Valor_Mobiliario') not in ('Ações Ordinárias', 'Ações Preferenciais', 'Units'):
                continue
            if (r.get('Data_Fim_Negociacao') or '').strip():
                continue
            por_cnpj[r['CNPJ_Companhia']].add(cod)
        for cnpj, cods in por_cnpj.items():
            tickers.setdefault(cnpj, sorted(cods))

    os.makedirs(SAIDA, exist_ok=True)
    if COMPLETO:
        for f in os.listdir(SAIDA):
            if f.endswith('.json'):
                os.remove(os.path.join(SAIDA, f))
    r = lambda v: [None if x is None else round(x) for x in v]
    novos = 0
    for cd, pers in periodos.items():
        nome, cnpj = nomes[cd]
        arq = os.path.join(SAIDA, f'{cd}.json')
        antigo = None
        if os.path.exists(arq):
            with open(arq, encoding='utf-8') as f:
                antigo = json.load(f)
        tk = tickers.get(cnpj) or CORRECOES.get(cd) or [t for t in (antigo or {}).get('t', []) if TICKER.fullmatch(t)]
        if not tk:
            continue
        tri, anual = {}, {}
        ytd = {}  # (ini, fim) acumulados
        for (ini, fim), v in pers.items():
            d = dias(ini, fim)
            if 80 <= d <= 100:
                tri[fim] = v
            elif 340 <= d <= 380:
                anual[fim] = (ini, v)
            if d > 100:
                ytd[(ini, fim)] = v
        # 4º trimestre = ano - acumulado de 9 meses (o ITR não traz o 4º tri)
        for fim, (ini, v) in anual.items():
            if fim in tri:
                continue
            y, m = mes_antes(fim, 3)
            nove = [vv for (i, f), vv in ytd.items() if i == ini and f.startswith(f'{y}-{m:02d}')]
            if nove:
                tri[fim] = [None if (a is None or b is None) else a - b for a, b in zip(v, nove[0])]
        if not tri and not anual:
            continue
        q = {l[0]: l for l in (antigo or {}).get('q', [])}
        a = {l[0]: l for l in (antigo or {}).get('a', [])}
        pls = patrimonio.get(cd, {})
        # Muitas empresas informam a quantidade de ações em milhares. Lucro ÷ LPA dá a quantidade
        # aproximada; ela decide se o número da CVM vale x1 ou x1000 (na dúvida, fica sem ações).
        escala = {}
        for (ini, fim), v in pers.items():
            lpa, qt = LPA.get((cd, ini, fim)), acoes.get((cnpj, fim))
            if not lpa or not qt or not v[3] or abs(v[3]) < 1000:
                continue
            est = abs(v[3]) * 1000 / lpa
            for fat in (1, 1000):
                if 0.5 <= qt * fat / est <= 2:
                    escala[fim] = fat
        def qt_ok(f):
            qt = acoes.get((cnpj, f))
            if not qt:
                return None
            fat = escala.get(f)
            if fat is None:  # vale a escala da data conferida mais próxima
                perto = sorted(escala, key=lambda g: abs(dias(g, f)))
                fat = escala[perto[0]] if perto else None
            if not fat:
                return None
            # algumas informam ações E lucro por ação em milhares: VP por ação implausível fica sem ações
            if f in pls and not 0.01 <= abs(pls[f][1] * 1000 / (qt * fat)) <= 1000:
                return None
            return qt * fat
        bal = lambda f: [round(pls[f][1]) if f in pls else None, qt_ok(f)]
        q.update({f: [f] + r(tri[f]) + bal(f) for f in tri})
        a.update({f: [f] + r(anual[f][1]) + bal(f) for f in anual})
        dados = {
            'n': nome.strip(), 'cd': cd, 't': tk, 'fin': bool(financeira.get(cd) or (antigo or {}).get('fin')),
            'q': [q[f] for f in sorted(q)], 'a': [a[f] for f in sorted(a)],
        }
        if dados != antigo:
            novos += 1
            with open(arq, 'w', encoding='utf-8') as f:
                json.dump(dados, f, ensure_ascii=False, separators=(',', ':'))
    # índice para a busca: todas as empresas que existem na pasta
    indice = []
    total = 0
    for f in os.listdir(SAIDA):
        if not f.endswith('.json') or f == 'indice.json':
            continue
        with open(os.path.join(SAIDA, f), encoding='utf-8') as fh:
            d = json.load(fh)
        total += 1
        ult = max([l[0] for l in d['q'] + d['a']] or [''])
        for t in d['t']:
            indice.append([t, d['cd'], d['n'], ult])
    # o mesmo código em duas empresas (ex.: holding e controlada): fica a de balanço mais recente
    melhor = {}
    for i in indice:
        if i[0] not in melhor or i[3] > melhor[i[0]][3]:
            melhor[i[0]] = i
    indice = sorted(i[:3] for i in melhor.values())
    arq = os.path.join(SAIDA, 'indice.json')
    antes = None
    if os.path.exists(arq):
        with open(arq, encoding='utf-8') as f:
            antes = json.load(f)
    # a data só muda quando algum dado mudou (evita commit diário sem novidade)
    gerado = HOJE.isoformat() if (novos or not antes or antes.get('itens') != indice) else antes.get('gerado')
    with open(arq, 'w', encoding='utf-8') as f:
        json.dump({'gerado': gerado, 'itens': indice}, f, ensure_ascii=False, separators=(',', ':'))
    print(f'{total} empresas, {len(indice)} códigos, {novos} arquivos alterados em {SAIDA}')


if __name__ == '__main__':
    main()

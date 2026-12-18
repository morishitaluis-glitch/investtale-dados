"""Notícias por empresa da bolsa, para a ferramenta "Lucro ou prejuízo" do InvestTale.

Lê os RSS públicos de portais de finanças, guarda só título, data, fonte e link (sem copiar o texto)
e marca a(s) empresa(s) citada(s) pelo código de negociação (PETR4) ou pelo nome (Petrobras).
Junta com o arquivo anterior e mantém os últimos DIAS dias: como cada RSS traz só os ~10 últimos
itens, ele precisa rodar de hora em hora para não perder notícias.

Uso:  python noticias_ativos.py [pasta_dados]
  lê   <pasta_dados>/resultados/indice.json   (lista de códigos -> empresa, gerada por resultados.py)
  grava <pasta_dados>/noticias-ativos.json
Só usa a biblioteca padrão do Python.
"""
import json
import os
import re
import sys
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape

BRT = timezone(timedelta(hours=-3))
UA = {'User-Agent': 'Mozilla/5.0 (compatible; investtale-dados/1.0; site educativo)'}
DIAS = 45
MAX_ITENS = 6000

FEEDS = [
    ('Money Times', 'https://www.moneytimes.com.br/feed/'),
    ('Seu Dinheiro', 'https://www.seudinheiro.com/feed/'),
    ('E-Investidor', 'https://einvestidor.estadao.com.br/feed/'),
    ('Suno', 'https://www.suno.com.br/noticias/feed/'),
    ('Investing.com', 'https://br.investing.com/rss/news_356.rss'),
    ('Valor Investe', 'https://valorinveste.globo.com/rss/valorinveste/'),
    ('Agência Brasil', 'https://agenciabrasil.ebc.com.br/rss/economia/feed.xml'),
]

# Nomes pelos quais a imprensa chama as empresas (raiz do código -> expressões regulares).
# Maiúsculas importam ("Vale" a mineradora, "vale" o verbo). Na dúvida, fica só o código (PETR4).
NOMES = {
    'PETR': [r'Petrobras'],
    # "Vale" sozinho pega "Vale investir?", "vale-alimentação"... então só com contexto de empresa
    'VALE': [r'Vale(?= \(VALE3\))', r'mineradora Vale', r'Vale S\.A',
             r'(?:da|na|pela|à|para a|com a|que a|e a|sobre a) Vale(?![-\w])(?! a pena| investir| lembrar| destacar| dizer)',
             r'^Vale (?:anuncia|divulga|aprova|tem|registra|reporta|lucra|paga|produz|eleva|reduz|vende|compra|fecha|conclui|'
             r'sobe|cai|dispara|recua|avança|mantém|confirma|assina|investe|prevê|projeta|retoma|supera)'],
    'ITUB': [r'Itaú(?! ?sa| BBA)', r'Itaú Unibanco'], 'ITSA': [r'Itaúsa'], 'BBDC': [r'Bradesco(?! Seguros)'],
    'BBAS': [r'Banco do Brasil'], 'SANB': [r'Santander'], 'BPAC': [r'BTG Pactual', r'BTG'], 'BPAN': [r'Banco Pan', r'Banco PAN'],
    'ABCB': [r'ABC Brasil'], 'BRSR': [r'Banrisul'], 'BMGB': [r'Banco BMG'],
    'BBSE': [r'BB Seguridade'], 'CXSE': [r'Caixa Seguridade'], 'PSSA': [r'Porto Seguro'], 'IRBR': [r'IRB(?:\(Re\)| Re| Brasil)'],
    'ABEV': [r'Ambev'], 'WEGE': [r'WEG'], 'MGLU': [r'Magazine Luiza', r'Magalu'], 'AMER': [r'Americanas'],
    'BHIA': [r'Casas Bahia'], 'LREN': [r'Lojas Renner', r'Renner'], 'AZZA': [r'Azzas', r'Arezzo'], 'VIVA': [r'Vivara'],
    'ASAI': [r'Assaí'], 'CRFB': [r'Carrefour Brasil', r'Atacadão'], 'PCAR': [r'GPA', r'Pão de Açúcar'], 'GMAT': [r'Grupo Mateus'],
    'RADL': [r'Raia ?Drogasil', r'RD Saúde'], 'PGMN': [r'Pague Menos'], 'HYPE': [r'Hypera'], 'FLRY': [r'Fleury'],
    'DASA': [r'Dasa'], 'ONCO': [r'Oncoclínicas'], 'QUAL': [r'Qualicorp'], 'HAPV': [r'Hapvida'], 'RDOR': [r"Rede D'Or", r'Rede D’Or'],
    'MATD': [r'Mater Dei'], 'NATU': [r'Natura'], 'NTCO': [r'Natura ?&? ?Co'], 'ALPA': [r'Alpargatas'], 'GRND': [r'Grendene'],
    'VULC': [r'Vulcabras'], 'SBFG': [r'Grupo SBF', r'Centauro'], 'LJQQ': [r'Quero-Quero'], 'PETZ': [r'Petz'],
    'CASH': [r'Méliuz'], 'ENJU': [r'Enjoei'], 'COGN': [r'Cogna'], 'YDUQ': [r'Yduqs'], 'ANIM': [r'Ânima'], 'SEER': [r'Ser Educacional'],
    'CSED': [r'Cruzeiro do Sul Educacional'], 'SMFT': [r'Smart ?Fit'], 'MULT': [r'Multiplan'], 'IGTI': [r'Iguatemi'], 'ALOS': [r'Allos'],
    'AXIA': [r'Axia', r'Eletrobras'], 'CMIG': [r'Cemig'], 'CPLE': [r'Copel'], 'SBSP': [r'Sabesp'], 'SAPR': [r'Sanepar'],
    'CSMG': [r'Copasa'], 'EQTL': [r'Equatorial'], 'ENGI': [r'Energisa'], 'EGIE': [r'Engie'], 'TAEE': [r'Taesa'],
    'CPFE': [r'CPFL'], 'NEOE': [r'Neoenergia'], 'ENEV': [r'Eneva'], 'ALUP': [r'Alupar'], 'ISAE': [r'ISA Energia', r'ISA CTEEP'],
    'AURE': [r'Auren'], 'LIGT': [r'Light(?! [a-z])'], 'CLSC': [r'Celesc'], 'SRNA': [r'Serena Energia'], 'PASS': [r'Compass'],
    'PRIO': [r'PRIO', r'PetroRio'], 'RECV': [r'PetroRecôncavo'], 'BRAV': [r'Brava Energia'], 'UGPA': [r'Ultrapar'],
    'VBBR': [r'Vibra(?! [a-z])'], 'RAIZ': [r'Raízen'], 'CSAN': [r'Cosan'], 'RAIL': [r'Rumo(?! a| ao| à)'], 'BRKM': [r'Braskem'],
    'UNIP': [r'Unipar'], 'GGBR': [r'Gerdau'], 'GOAU': [r'Metalúrgica Gerdau'], 'USIM': [r'Usiminas'], 'CSNA': [r'CSN(?! Mineração)'],
    'CMIN': [r'CSN Mineração'], 'FESA': [r'Ferbasa'], 'BRAP': [r'Bradespar'], 'SUZB': [r'Suzano'], 'KLBN': [r'Klabin'],
    'DXCO': [r'Dexco'], 'RANI': [r'Irani'], 'JBSS': [r'JBS'], 'BRFS': [r'BRF'], 'MRFG': [r'Marfrig'], 'BEEF': [r'Minerva'],
    'MBRF': [r'MBRF'], 'CAML': [r'Camil'], 'MDIA': [r'M\. ?Dias Branco'], 'SMTO': [r'São Martinho'], 'JALL': [r'Jalles'],
    'SLCE': [r'SLC Agrícola'], 'AGRO': [r'BrasilAgro'], 'TTEN': [r'3tentos'], 'SOJA': [r'Boa Safra'], 'VITT': [r'Vittia'],
    'EMBJ': [r'Embraer'], 'EMBR': [r'Embraer'], 'AZUL': [r'Azul(?! [a-z])'], 'GOLL': [r'Gol Linhas', r'Gol(?! [a-z])(?!-)'],
    'MOTV': [r'Motiva', r'CCR(?! [a-z])'], 'ECOR': [r'EcoRodovias', r'Ecorodovias'], 'STBP': [r'Santos Brasil'], 'HBSA': [r'Hidrovias do Brasil'],
    'RENT': [r'Localiza'], 'MOVI': [r'Movida'], 'SIMH': [r'Simpar'], 'JSLG': [r'JSL'], 'VAMO': [r'VAMO3'], 'TGMA': [r'Tegma'],
    'POMO': [r'Marcopolo'], 'RAPT': [r'Randon(?:corp)?'], 'TUPY': [r'Tupy'], 'MYPK': [r'Iochpe', r'Maxion'], 'FRAS': [r'Fras-le', r'Frasle'],
    'LEVE': [r'Mahle'], 'ROMI': [r'Romi(?! [a-z])'], 'KEPL': [r'Kepler Weber'], 'INTB': [r'Intelbras'], 'POSI': [r'Positivo Tecnologia'],
    'TOTS': [r'Totvs', r'TOTVS'], 'LWSA': [r'Locaweb', r'LWSA'], 'VIVT': [r'Vivo(?! [a-z])', r'Telefônica Brasil'], 'TIMS': [r'TIM(?! [a-z])'],
    'OIBR': [r'Oi S\.?A', r'operadora Oi'], 'BRIT': [r'Brisanet'], 'FIQE': [r'Unifique'], 'CYRE': [r'Cyrela'], 'MRVE': [r'MRV'],
    'DIRR': [r'Direcional'], 'CURY': [r'Cury'], 'TEND': [r'Tenda(?! [a-z])'], 'EZTC': [r'Eztec', r'EZTec'], 'EVEN': [r'EVEN3'],
    'JHSF': [r'JHSF'], 'MDNE': [r'Moura Dubeux'], 'LAVV': [r'Lavvi'], 'TRIS': [r'Trisul'], 'PLPL': [r'Plano ?& ?Plano'],
    'HBOR': [r'Helbor'], 'GFSA': [r'Gafisa'], 'MTRE': [r'Mitre'], 'CVCB': [r'CVC(?! [a-z])'], 'CIEL': [r'Cielo'],
    'AMBP': [r'Ambipar'], 'ORVR': [r'Orizon'], 'SEQL': [r'Sequoia Logística'], 'PNVL': [r'Panvel'], 'BLAU': [r'Blau Farmacêutica'],
    'ODPV': [r'Odontoprev'], 'GGPS': [r'GPS Participações', r'Grupo GPS'], 'TFCO': [r'Track ?& ?Field'], 'CEAB': [r'C&A'],
    'RIAA': [r'Riachuelo', r'Guararapes'], 'AMAR': [r'Marisa(?! [a-z])'], 'WHRL': [r'Whirlpool'], 'TASA': [r'Taurus'],
    'ELMD': [r'Eletromidia'], 'SHOW': [r'T4F'], 'ZAMP': [r'Zamp'], 'MEAL': [r'IMC(?! [a-z])'], 'EUCA': [r'Eucatex'],
    'ETER': [r'Eternit'], 'ARML': [r'Armac'], 'MILS': [r'Mills(?! [a-z])'], 'BMOB': [r'Bemobi'], 'DESK': [r'Desktop'],
    'VVEO': [r'CM Hospitalar', r'Viveo'], 'OPCT': [r'OceanPact'], 'BRBI': [r'BR Partners'], 'PORT': [r'Wilson Sons'],
}

TICKER = re.compile(r'\b([A-Z]{4}(?:3|4|5|6|11))\b')


def baixar(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def limpar(t):
    return re.sub(r'\s+', ' ', unescape(re.sub(r'<[^>]+>', ' ', t or ''))).strip()


def ler_feed(fonte, url):
    raiz = ET.fromstring(baixar(url))
    for it in raiz.iter('item'):
        titulo = limpar(it.findtext('title'))
        link = (it.findtext('link') or '').strip()
        if not titulo or not link.startswith('http'):
            continue
        try:
            quando = parsedate_to_datetime(it.findtext('pubDate')).astimezone(BRT)
        except Exception:
            continue
        # a descrição só serve para achar a empresa; não é guardada
        yield titulo, link, fonte, quando, limpar(it.findtext('description'))[:600]


def montar_indice(pasta):
    with open(os.path.join(pasta, 'resultados', 'indice.json'), encoding='utf-8') as f:
        itens = json.load(f)['itens']  # [código, cd_cvm, nome]
    por_codigo = {t: str(cd) for t, cd, _ in itens}
    por_raiz = {}
    for t, cd, _ in itens:
        por_raiz.setdefault(t[:4], str(cd))
    nomes = []
    for raiz, exprs in NOMES.items():
        cd = por_raiz.get(raiz)
        if cd:
            nomes.append((re.compile(r'(?<![\w])(?:' + '|'.join(exprs) + r')(?![\w])'), cd))
    return por_codigo, nomes


def empresas(texto, por_codigo, nomes):
    achou = []
    for t in TICKER.findall(texto):
        cd = por_codigo.get(t)
        if cd and cd not in achou:
            achou.append(cd)
    for rx, cd in nomes:
        if cd not in achou and rx.search(texto):
            achou.append(cd)
    return achou


def chave_link(l):
    return re.sub(r'[?#].*$', '', l).rstrip('/').lower()


def main():
    pasta = sys.argv[1] if len(sys.argv) > 1 else 'dados'
    destino = os.path.join(pasta, 'noticias-ativos.json')
    por_codigo, nomes = montar_indice(pasta)

    antigos = []
    if os.path.exists(destino):
        try:
            with open(destino, encoding='utf-8') as f:
                antigos = json.load(f).get('itens', [])
        except Exception:
            antigos = []
    vistos = {chave_link(i['l']) for i in antigos}

    novos, falhas = [], []
    for fonte, url in FEEDS:
        try:
            for titulo, link, fnt, quando, desc in ler_feed(fonte, url):
                k = chave_link(link)
                if k in vistos:
                    continue
                emp = empresas(titulo + ' \n ' + desc, por_codigo, nomes)
                if not emp:
                    continue
                vistos.add(k)
                novos.append({'t': titulo, 'l': link, 'f': fnt, 'd': quando.isoformat(timespec='minutes'), 'e': emp})
        except Exception as e:  # um portal fora do ar não derruba os outros
            falhas.append(f'{fonte}: {e}')

    limite = (datetime.now(BRT) - timedelta(days=DIAS)).isoformat(timespec='minutes')
    todos = [i for i in novos + antigos if i['d'] >= limite]
    todos.sort(key=lambda i: i['d'], reverse=True)
    todos = todos[:MAX_ITENS]

    saida = {
        'gerado': datetime.now(BRT).isoformat(timespec='minutes'),
        'dias': DIAS,
        'fontes': [f for f, _ in FEEDS],
        'itens': todos,
    }
    os.makedirs(pasta, exist_ok=True)
    with open(destino, 'w', encoding='utf-8') as f:
        json.dump(saida, f, ensure_ascii=False, separators=(',', ':'))
    print(f'{destino}: {len(novos)} novas, {len(todos)} no total ({DIAS} dias).')
    for x in falhas:
        print('  falhou', x)


if __name__ == '__main__':
    main()

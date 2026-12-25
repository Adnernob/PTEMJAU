"""Jaú: fontes públicas JLSoft, Câmara Municipal e Fiorilli. Nenhuma autenticação."""
import calendar
import collections
import datetime as dt
from decimal import Decimal
import json
import re
import time
import unicodedata
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.robotparser import RobotFileParser

PORTAL = 'https://portallegislativo.jlsoft.com.br/wpHome.aspx?Propositura,24='
ROSTER = 'https://camarajau.sp.gov.br/vereadores/'
FINANCE = 'http://servicos.jau.sp.gov.br:8079/transparenciacamara/VersaoJson/Despesas/'
FINANCE_DOC = 'http://servicos.jau.sp.gov.br:8079/transparenciacamara/versaoJson/DadosAbertos/'
AGENT = 'PTemJau-Radar/1.0 (public legislative data; https://github.com/Adnernob/PTEMJAU)'
ROW = '[id^="W0018GrdproposituraContainerRow_"]'
FIELDS = ('span_W0018vPROPOSITURA_', 'span_W0018vNUMERO_', 'span_W0018vDATAPROPOSITURA_', 'span_W0018vVWPROPOSITURA_DS_NOME_', 'span_W0018VWPROPOSITURA_DS_EMENTA_')


def norm(s):
    s = unicodedata.normalize('NFKD', str(s or '').casefold())
    return ' '.join(re.sub(r'[^a-z0-9 ]', ' ', ''.join(c for c in s if not unicodedata.combining(c))).split())


def parse_proposal(fields, year):
    tipo, numero, data, autor, texto = [' '.join(x.split()) for x in fields]
    numero = re.sub(r'\s+', '', numero)
    d = dt.datetime.strptime(re.sub(r'\s+', '', data), '%d/%m/%Y').date()
    if d.year != year or not re.fullmatch(r'\d+/'+str(year), numero) or not tipo or not texto or not autor:
        raise ValueError(f'Registro JLSoft incompleto ou fora do exercício: {tipo} {numero} {data}')
    return dict(tipo=tipo, numero=numero, data=d.isoformat(), autor=autor, texto=texto)


def resolve_author(author, roster):
    def short(s):
        return re.sub(r'^(?:dr|dra|vereador|vereadora|reporter) ', '', norm(s))
    aliases = collections.defaultdict(set)
    for v in roster:
        for name in (v['nome'], v['ap'], *v.get('aliases', [])):
            for key in {norm(name), short(name)}:
                if key: aliases[key].add(v['id'])
    found = set()
    for name in re.split(r'\s*[;\n]\s*', author):
        matches = aliases.get(norm(name), set()) or aliases.get(short(name), set())
        if len(matches)==1: found.update(matches)
    return sorted(found)


def robots_delay(url, origin, minimum=1.5):
    rp=RobotFileParser(); rp.set_url(origin+'/robots.txt')
    try:
        with urlopen(Request(rp.url,headers={'User-Agent':AGENT}),timeout=15) as response:
            rp.parse(response.read().decode('utf-8','replace').splitlines())
    except HTTPError as e:
        if e.code==404:return minimum
        raise RuntimeError(f'Não foi possível verificar regras de acesso: HTTP {e.code}') from e
    if not rp.can_fetch(AGENT,url): raise RuntimeError(f'A fonte não permite coleta automática: {url}')
    return max(minimum, rp.crawl_delay(AGENT) or rp.crawl_delay('*') or 0)


def checked_goto(page,url):
    response=page.goto(url,wait_until='domcontentloaded',timeout=60000)
    if not response or response.status != 200:
        raise RuntimeError(f'Fonte indisponível: {url} HTTP {response.status if response else "sem resposta"}')


def current_roster(page, delay):
    checked_goto(page,ROSTER)
    links=page.locator('a[href*="vereador/"]').evaluate_all('(els)=>els.map(e=>[e.getAttribute("href"),e.innerText.trim()])')
    roster=[];seen=set()
    for href,ap in links:
        href=href.replace('\\','/')
        m=re.fullmatch(r'https://camarajau\.sp\.gov\.br/vereador/(\d+)',href)
        if not m or not ap: raise ValueError('Link de vereador inesperado')
        vid=int(m[1]);
        if vid in seen:continue
        seen.add(vid); time.sleep(delay);checked_goto(page,href)
        fields={}
        for v in page.locator('span.parlamentar-dados').all_inner_texts():
            k,sep,value=v.partition(':')
            if sep and k.strip() in ('Nome','Partido','Telefone','E-mail'):fields[k.strip()]=value.strip()
        if not fields.get('Nome') or not fields.get('Partido'):raise ValueError(f'Ficha sem nome/partido: {href}')
        roster.append(dict(id=vid,nome=fields['Nome'],ap=ap,partido=fields['Partido'],url=href,aliases=[],email=fields.get('E-mail',''),telefone=fields.get('Telefone','')))
    if len(roster)!=17:raise RuntimeError(f'Esperados 17 integrantes atuais, encontramos {len(roster)}; conferir composição.')
    print(f'  Câmara: {len(roster)} vereadores atuais',flush=True)
    return roster


def read_rows(page,year):
    rows=page.locator(ROW).evaluate_all('''(rows, prefixes)=>rows.map(row=>prefixes.map(p=>{const el=row.querySelector('[id^="'+p+'"]'); return el ? el.textContent : ''}))''',list(FIELDS))
    return [parse_proposal(r,year) for r in rows]


def signature(rows):
    return tuple((r['tipo'],r['numero'],r['data'],r['autor'],r['texto']) for r in rows)


def post_click(page, locator, delay):
    time.sleep(delay)
    with page.expect_response(lambda r:r.request.method=='POST' and '/wpHome.aspx' in r.url,timeout=60000) as pending:
        locator.click(timeout=30000)
    response=pending.value
    if response.status!=200:raise RuntimeError(f'JLSoft: HTTP {response.status} durante consulta')
    response.finished()
    # GeneXus atualiza o grid assincronamente, com sobreposição de uma linha.
    page.wait_for_timeout(1200)


def query(page,year,type_num,delay,max_pages=2500,page_limit=None):
    checked_goto(page,PORTAL)
    page.locator(f'#W0018vCHEKTIPO_{type_num:04}').check(timeout=30000)
    page.locator('#W0018vANO').fill(str(year))
    post_click(page,page.locator('#W0018CONSULTAR'),delay)
    page.locator(ROW).first.or_(page.get_by_text('Nenhum Registro encontrado.',exact=True)).wait_for(timeout=30000)
    if not page.locator(ROW).count():
        if page.get_by_text('Nenhum Registro encontrado.',exact=True).is_visible():return []
        raise RuntimeError('JLSoft: resultado vazio sem confirmação')
    out={}; seen_pages=set(); previous=None
    for i in range(max_pages):
        rows=read_rows(page,year); sig=signature(rows)
        if not sig: raise RuntimeError('JLSoft: página desapareceu durante consulta')
        if sig==previous:
            # O botão continua habilitado mesmo no final. Só termina após POST válido
            # seguido de página idêntica; em página cheia, uma segunda confirmação.
            if len(rows)==6:
                post_click(page,page.locator('#W0018PROXIMO'),delay)
                if signature(read_rows(page,year))!=sig: raise RuntimeError('JLSoft: paginação instável; repetir coleta')
            return list(out.values())
        if sig in seen_pages: raise RuntimeError('JLSoft: ciclo de páginas detectado')
        seen_pages.add(sig);previous=sig
        for key,r in zip(sig,rows): out[key]=r
        if page_limit and i+1>=page_limit:return list(out.values())
        if not page.locator('#W0018PROXIMO').is_visible():return list(out.values())
        post_click(page,page.locator('#W0018PROXIMO'),delay)
    raise RuntimeError('JLSoft: limite de páginas atingido; coleta rejeitada')


def to_radar(roster, records, hoje):
    start=(int(hoje[:4])-1)//4*4+1; ini=f'{start}-01-01'; fim=f'{start+3}-12-31'
    ids={v['id'] for v in roster}; tipos={}; mats={}; extra={}; unmatched=collections.Counter()
    for r in records:
        if not ini<=r['data']<=hoje:raise ValueError('Data fora da legislatura')
        tp=r['tipo']; tipos[tp]=dict(id=tp,descricao=tp,sigla=tp)
        key=f'{norm(tp).replace(" ","-")}-{r["numero"].replace("/","-")}'
        m=mats.setdefault(key,dict(id=key,tipo=tp,codigo=f'{tp} {r["numero"]}',ementa=r['texto'],data_apresentacao=r['data'],autores=[],resultado='',link=PORTAL))
        if (m['ementa'],m['data_apresentacao'])!=(r['texto'],r['data']):raise ValueError(f'Propositura conflitante: {key}')
        who=resolve_author(r['autor'],roster)
        if not who:
            author=r['autor'];ek='o:'+norm(author);extra[ek]=dict(id=ek,tipo=2,object_id=None,nome=author,cargo='');who=[ek];unmatched[author]+=1
        m['autores']=list(dict.fromkeys(m['autores']+who))
    for name,n in unmatched.most_common(15):print(f'  Autoria fora da composição atual: {name} ({n})',flush=True)
    return dict(leg=dict(id=1,data_inicio=ini,data_fim=fim),mand=[dict(parlamentar=v['id'],legislatura=1,data_inicio_mandato=None,data_fim_mandato=None,votos_recebidos=None) for v in roster],parl=[dict(id=v['id'],nome_completo=v['nome'],nome_parlamentar=v['ap'],ativo=True,email=v['email'],telefone=v['telefone'],fotografia='',url=v['url']) for v in roster],fil=[dict(parlamentar=v['id'],partido=v['partido'],data=ini,data_desfiliacao=None) for v in roster],part=[dict(id=x,sigla=x) for x in sorted({v['partido'] for v in roster})],sess=[],just=[],pres=[],tipos=list(tipos.values()),autores=[dict(id=i,tipo=1,object_id=i,nome='',cargo='') for i in sorted(ids)]+list(extra.values()),tipoautor=[dict(id=1,descricao='Parlamentar'),dict(id=2,descricao='Outro')],regs=[],votos=[],mesa=[],mesas=[],cargos=[],mats=list(mats.values()))


def coletar(hoje, sample=False):
    from playwright.sync_api import sync_playwright
    legislative_delay=robots_delay(PORTAL,'https://portallegislativo.jlsoft.com.br')
    roster_delay=robots_delay(ROSTER,'https://camarajau.sp.gov.br')
    start=(int(hoje[:4])-1)//4*4+1; records=[]
    with sync_playwright() as p:
        browser=p.chromium.launch()
        try:
            page=browser.new_page();roster=current_roster(page,roster_delay)
            for year in ([int(hoje[:4])] if sample else range(start,int(hoje[:4])+1)):
                for typ in ([7] if sample else range(1,14)):
                    rows=query(page,year,typ,legislative_delay,page_limit=5 if sample else None)
                    records.extend(rows);print(f'  JLSoft {year} tipo {typ}: {len(rows)} registros',flush=True)
        finally:browser.close()
    return to_radar(roster,records,hoje)


def cents(value):
    v=str(value).strip()
    if ',' in v:v=v.replace('.','').replace(',','.')
    return int((Decimal(v)*100).quantize(Decimal('1')))


def aggregate_paid(rows):
    if not isinstance(rows,list):raise ValueError('Resposta financeira não é lista')
    out={};seen=set()
    for r in rows:
        if norm(r['NOMEEMPRESA'])!='camara municipal de jahu':raise ValueError('Entidade financeira diferente da Câmara de Jahu')
        pk=r['PKEMP']
        if not pk or pk in seen:raise ValueError('Empenho duplicado ou sem identificador')
        seen.add(pk)
        paid=cents(r['PAGO_ATE_A_DATA'])
        doc=re.sub(r'\D','',r['CPFFORMATADO'] or '');key=doc if len(doc)==14 else 'pf'
        name=' '.join(r['NOMEFOR'].split()) if key!='pf' else ''
        if not paid:continue
        v=out.setdefault(key,[name,0,0]);v[1]+=paid;v[2]+=1
    return out


def monthly_delta(current,previous):
    out={}
    for k in current.keys()|previous.keys():
        a=current.get(k,['',0,0]);b=previous.get(k,['',0,0]);delta=a[1]-b[1]
        if delta:out[k]=[a[0] or b[0],delta,max(0,a[2]-b[2])]
    return out


def finance_json(params):
    request=Request(FINANCE+'?'+urlencode(params),headers={'User-Agent':AGENT})
    for attempt in range(3):
        try:
            with urlopen(request,timeout=60) as result:
                return json.loads(result.read().decode('utf-8-sig'))
        except HTTPError as e:
            if e.code not in (500,502,503,504) or attempt==2:
                raise
            delay=30*(attempt+1)
            print(f'  Fiorilli HTTP {e.code}: nova tentativa em {delay}s',flush=True)
            e.close()
            time.sleep(delay)


def paid_at(year,month,day):
    params=dict(ConectarExercicio=year,Listagem='DespesasGerais',DiaInicioPeriodo='01',MesInicialPeriodo='01',DiaFinalPeriodo=f'{day:02}',MesFinalPeriodo=f'{month:02}',Ano=year,Empresa=1,MostrarFornecedor='True',MostraDadosConsolidado='False',UFParaFiltroCOVID='',MostrarCNPJFornecedor='True',ApenasIDEmpenho='False')
    rows=finance_json(params)
    if not rows:raise RuntimeError(f'Portal financeiro vazio em {year}-{month:02}')
    return aggregate_paid(rows)


def official_paid_at(year,month,day):
    params=dict(ConectarExercicio=year,Listagem='DespesasPorOrgao',DiaInicioPeriodo='01',MesInicialPeriodo='01',DiaFinalPeriodo=f'{day:02}',MesFinalPeriodo=f'{month:02}',Ano=year,Empresa=1,MostraDadosConsolidado='False')
    rows=finance_json(params)
    if not rows or any(norm(r['DESCRICAO'])!='camara municipal' or str(r['EMPRESA'])!='1' for r in rows):
        raise ValueError('Resumo financeiro oficial inesperado')
    return sum(cents(r['PAGO']) for r in rows)


def gastos(hoje):
    date=dt.date.fromisoformat(hoje); start=(date.year-1)//4*4+1
    G={}; totals={}; F={};pf=prop=0
    for year in range(start,date.year+1):
        prev={}
        for month in range(1,(date.month if year==date.year else 12)+1):
            day=date.day if (year,month)==(date.year,date.month) else calendar.monthrange(year,month)[1]
            time.sleep(1.5);cur=paid_at(year,month,day);diff=monthly_delta(cur,prev);prev=cur;ms=f'{year}-{month:02}'
            totals[ms]=sum(x[1] for x in diff.values());G[ms]=diff
            print(f'  Fiorilli {ms}: R$ {totals[ms]/100:,.2f} pagos (variação acumulada)',flush=True)
        time.sleep(1.5)
        check=official_paid_at(year,month,day)
        if sum(totals[m] for m in totals if m.startswith(str(year)))!=check or sum(x[1] for x in prev.values())!=check:raise ValueError(f'Divergência de total anual {year} com resumo financeiro oficial')
        print(f'  Fiorilli {year}: total conferido no resumo oficial R$ {check/100:,.2f}',flush=True)
    for month,rows in G.items():
        for k,(name,v,n) in rows.items():
            if k=='pf':pf+=v
            elif norm(name).startswith('camara municipal'):prop+=v
            else:
                f=F.setdefault(k,dict(n=name,d=k,v=0,q=0,m={}));f['v']+=v;f['q']+=n;f['m'][month]=v
    L=sorted((f for f in F.values() if f['v']>0),key=lambda f:-f['v'])
    months=sorted(totals)
    return dict(de=months[0],ate=months[-1],total=sum(totals.values()),meses=[[m,totals[m]] for m in months],pf=pf,propria=prop,quem=[[f['n'],f['d'],f['v'],f['q'],sorted(f['m'].items())] for f in L],fonte='Portal da Transparência da Câmara de Jaú (Fiorilli)',url=FINANCE_DOC)

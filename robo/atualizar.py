#!/usr/bin/env python3
"""Robô do Radar para câmaras que usam o SAPL, na versão 3.1 (Interlegis/Senado) ou na versão antiga (OpenLegis).
Ele descobre sozinho qual das duas a câmara usa.

Quando a câmara não deixa robôs lerem o sistema dela, ele respeita e usa outras fontes:
  - planilhas enviadas pela câmara, na pasta planilhas/ (vereadores, propostas e presencas, em .xlsx ou .csv);
  - em São Paulo, os gastos da câmara publicados pelo Tribunal de Contas do Estado.

Tudo que muda de uma cidade para outra está em cidade.json. Aqui não precisa mexer.
Se a coleta vier incompleta ou estranha, o robô para com erro e o site continua
com a última versão boa.

  python robo/atualizar.py              # coleta tudo e monta o site
  python robo/atualizar.py --testar     # só diz se a câmara serve, sem gravar nada
"""
import collections, csv, datetime, io, json, os, re, sys, time, unicodedata, urllib.error, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SITE = os.path.join(RAIZ, "site")
with open(os.path.join(RAIZ, "cidade.json"), encoding="utf-8") as f:
    CFG = json.load(f)
BASE = (CFG.get("endereco_do_sistema") or "").rstrip("/")
if not CFG.get("endereco_do_site"):  # sem domínio próprio: usa o endereço gratuito do GitHub
    _dono, _, _repo = os.environ.get("GITHUB_REPOSITORY", "/").partition("/")
    CFG["endereco_do_site"] = f"https://{_dono}.github.io/{_repo}/" if _repo else BASE
UA = f"Mozilla/5.0 (compatible; RadarCidadao/1.0; projeto civico; +{CFG['endereco_do_site']})"
AGORA = datetime.datetime.now(ZoneInfo("America/Sao_Paulo"))
HOJE = AGORA.date().isoformat()


def pausa_pedida():
    """Muitas câmaras dizem em /robots.txt quantos segundos esperar entre uma leitura e outra. O robô obedece."""
    try:
        r = urllib.request.Request(BASE + "/robots.txt", headers={"User-Agent": UA})
        txt = urllib.request.urlopen(r, timeout=60).read().decode("utf-8", "ignore")
        geral = re.split(r"(?im)^user-agent:\s*\*\s*$", txt)[1:]
        m = re.search(r"(?im)^crawl-delay:\s*(\d+)", re.split(r"(?im)^user-agent:", geral[-1])[0]) if geral else None
        return min(int(m.group(1)), 60) if m else 1
    except urllib.error.HTTPError as e:
        return 1 if e.code == 404 else 60  # 404: a câmara não pediu intervalo nenhum
    except Exception:
        return 60  # não deu para ler a regra: na dúvida, vai devagar


def proibido():
    """A câmara pediu no robots.txt que nenhum robô leia o sistema? O robô obedece."""
    try:
        r = urllib.request.Request(BASE + "/robots.txt", headers={"User-Agent": UA})
        txt = urllib.request.urlopen(r, timeout=60).read().decode("utf-8", "ignore").replace("\r", "")
    except Exception:
        return False
    geral = re.split(r"(?im)^user-agent:\s*\*\s*$", txt)[1:]
    return any(re.search(r"(?im)^disallow:\s*/\s*$", re.split(r"(?im)^user-agent:", g)[0]) for g in geral)


PAUSA, ULTIMA, LEITURAS, INICIO = None, 0.0, 0, time.time()


def abrir(url, tries=4):
    global PAUSA, ULTIMA, LEITURAS
    LEITURAS += 1
    if PAUSA is None:
        PAUSA = pausa_pedida()
        print(f"  intervalo entre leituras: {PAUSA}s", flush=True)
    err = None
    for t in range(tries):
        time.sleep(max(0, ULTIMA + PAUSA - time.time()))
        ULTIMA = time.time()
        try:
            r = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
            with urllib.request.urlopen(r, timeout=60) as f:
                return f.read()
        except urllib.error.HTTPError as e:
            if e.code in (400, 401, 403, 404):
                raise RuntimeError(f"a Câmara recusou {url}: erro {e.code}")
            err = e
        except Exception as e:  # rede instável ou servidor ocupado: espera e tenta de novo
            err = e
        time.sleep(3 + 4 * t)
    raise RuntimeError(f"falha ao buscar {url}: {err!r}")


def tudo(caminho, **filtros):
    """Baixa todas as páginas de uma lista e confere se veio a quantidade que o sistema anunciou."""
    out, pg = [], 1
    while True:
        q = urllib.parse.urlencode({**filtros, "o": "id", "page_size": 100, "page": pg})
        d = json.loads(abrir(f"{BASE}/api/{caminho}/?{q}"))
        out += d["results"]
        if not d["pagination"]["next_page"]:
            break
        pg += 1
    unicos = list({x["id"]: x for x in out}.values())
    if len(unicos) < d["pagination"]["total_entries"]:
        raise RuntimeError(f"{caminho}: vieram {len(unicos)} de {d['pagination']['total_entries']}")
    print(f"  {caminho}: {len(unicos)}", flush=True)
    return unicos


def recentes(caminho, serve):
    """Lê do mais novo para o mais antigo e para quando só vier dado de mandatos passados."""
    out, pg, vazias = {}, 1, 0
    while True:
        d = json.loads(abrir(f"{BASE}/api/{caminho}/?o=-id&page_size=100&page={pg}"))
        bons = [x for x in d["results"] if serve(x)]
        out.update({x["id"]: x for x in bons})
        vazias = 0 if bons else vazias + 1
        if not d["pagination"]["next_page"] or vazias == 2:
            break
        pg += 1
    print(f"  {caminho}: {len(out)} deste mandato ({pg} de {d['pagination']['total_pages']} páginas)", flush=True)
    return list(out.values())


# ------------------------------------------------------------------ versão antiga do sistema
def antigo():
    """A versão antiga responde em /@@vereadores; a 3.1 não tem essa página."""
    global LISTA
    try:
        LISTA = [x["id"] for x in json.loads(abrir(BASE + "/@@vereadores", 2))["items"]]
        return True
    except Exception:
        return False


def coletar_antigo():
    """Lê vereador por vereador e devolve os dados no mesmo formato da versão 3.1, para o resto do robô ser um só."""
    global LINK_MATERIA, LINK_VEREADOR
    LINK_MATERIA = BASE + "/consultas/materia/materia_mostrar_proc?cod_materia="
    LINK_VEREADOR = BASE + "/consultas/parlamentar/parlamentar_mostrar_proc?cod_parlamentar="
    leg, parl, mand, fil, part = None, [], [], [], {}
    sess, pres, just, regs, votos, mats, tipos, mesa, cargos = {}, [], [], {}, [], {}, {}, [], {}

    def materia(chave, titulo_, tipo, ementa, data, emenda=False, so_voto=False, res=""):
        m = re.match(r"(.+?)\s+(\d+)\s*/\s*(\d{4})", titulo_)
        tipos.setdefault(tipo, dict(id=tipo, descricao=tipo, sigla=m.group(1) if m else titulo_))
        nova = dict(id=chave, tipo=tipo, sigla=m.group(1) if m else titulo_, numero=m.group(2) if m else "", ano=m.group(3) if m else "", codigo=titulo_,
                    ementa=ementa or "", data_apresentacao=data, autores=[], resultado=res, emenda=emenda, so_voto=so_voto)
        if chave not in mats or mats[chave]["so_voto"] and not so_voto:
            mats[chave] = nova
        return mats[chave]

    for vid in LISTA:
        url = f"{BASE}/@@vereadores/{vid}?page_size=50"
        b = json.loads(abrir(url))
        atuais = [m for m in b["mandatos"] if (m["start"] or "9") <= HOJE <= (m["end"] or "9999")]
        if not atuais:
            print(f"  ignorado (sem mandato atual): {b['title']}", flush=True)
            continue
        m0 = atuais[0]
        ini, fim = f"{m0['legislatura_ano_inicio']}-01-01", f"{m0['legislatura_ano_fim']}-12-31"
        leg = leg or dict(id=1, data_inicio=ini, data_fim=fim)
        vid = int(vid)
        foto_ = (b.get("image") or [{}])[0].get("download") or b.get("url_foto") or ""
        parl.append(dict(id=vid, nome_completo=b["title"], nome_parlamentar=b.get("nome_exibicao") or b["title"], ativo=True, email=b.get("email"),
                         telefone=b.get("telefone_gabinete"), fotografia=foto_, cropping=""))
        for m in b["mandatos"]:
            if m["legislatura_ano_inicio"] == m0["legislatura_ano_inicio"]:
                mand.append(dict(parlamentar=vid, legislatura=1, data_inicio_mandato=m["start"], data_fim_mandato=m["end"], votos_recebidos=m.get("votos")))
        pa = b.get("partido_atual") or {}
        part[pa.get("sgl") or "?"] = dict(id=pa.get("sgl") or "?", sigla=pa.get("sgl") or "?")
        fil.append(dict(parlamentar=vid, partido=pa.get("sgl") or "?", data=ini, data_desfiliacao=None))
        for x in b.get("mesas") or []:
            if (x.get("start") or "9") <= HOJE <= (x.get("end") or "0"):
                cargos[x["title"]] = dict(id=x["title"], descricao=x["title"])
                mesa.append(dict(parlamentar=vid, mesa_diretora=1, cargo=x["title"]))

        def paginas(parte, filtro):
            """Todas as páginas de uma parte da ficha, conferindo o total anunciado."""
            out, pg = [], 1
            while True:
                d = json.loads(abrir(f"{url}{filtro}&page_{parte}={pg}")).get(parte) or dict(items=[], total=0)
                out += d["items"]
                if not d["items"] or len(out) >= d["total"]:
                    break
                pg += 1
            if len(out) < d["total"]:
                raise RuntimeError(f"{b['title']}, {parte}: vieram {len(out)} de {d['total']}")
            return out

        np = 0
        for ano in range(int(ini[:4]), int(HOJE[:4]) + 1):
            if (b.get("ui") or {}).get("showFrequencia"):
                for x in paginas("frequencia", f"&ano_frequencia={ano}"):
                    sess[x["sessao_id"]] = dict(id=x["sessao_id"], data_inicio=x["data_sessao"], legislatura=1)
                    if x["frequencia"] == "P":
                        pres.append(dict(sessao_plenaria=x["sessao_id"], parlamentar=vid))
                    elif x["frequencia"] == "A":
                        just.append(dict(sessao_plenaria=x["sessao_id"], parlamentar=vid))
            for x in paginas("proposicoes", f"&ano_proposicoes={ano}"):
                d_ = x.get("data_apresentacao") or ""
                if not re.match(r"\d\d/\d\d/\d{4}$", d_) or re.match(r"parecer|oficio|relatorio", nm(x["tipo"])):
                    continue
                em = x["item_kind"] != "materia"
                it = materia(("e" if em else "") + x["id"], x["title"], x["tipo"], x.get("ementa"), f"{d_[6:]}-{d_[3:5]}-{d_[:2]}", em, res=x.get("ultima_votacao_resultado") or "")
                if vid not in it["autores"]:
                    it["autores"].append(vid)
                np += 1
        nv, pg = 0, 1
        while True:  # votos vêm do mais novo para o mais antigo: para ao sair do mandato
            its = (json.loads(abrir(f"{url}&page_votacoes={pg}")).get("votacoes") or dict(items=[]))["items"]
            for x in its:
                if x["data_sessao"] >= ini:
                    k = str(x["cod_materia"])
                    materia(k, x["title"], x["tipo"], x.get("ementa"), x["data_sessao"], so_voto=True)
                    regs[x["id"]] = dict(id=x["id"], materia=k, data_hora=x["data_sessao"])
                    votos.append(dict(votacao=x["id"], parlamentar=vid, voto={"sim": "Sim", "nao": "Não", "abstencao": "Abstenção"}.get(x["voto_classe"], "")))
                    nv += 1
            if len(its) < 50 or its[-1]["data_sessao"] < ini:
                break
            pg += 1
        print(f"  {b['title']}: {np} propostas, {nv} votos", flush=True)
    if not leg:
        sys.exit("A Câmara não cadastrou os mandatos atuais: esta cidade não serve.")
    ids = [p["id"] for p in parl]
    return dict(leg=leg, mand=mand, parl=parl, fil=fil, part=list(part.values()), sess=list(sess.values()), just=just, pres=pres,
                tipos=list(tipos.values()), autores=[dict(id=i, tipo=1, object_id=i, nome="", cargo="") for i in ids],
                tipoautor=[dict(id=1, descricao="Parlamentar")], regs=list(regs.values()), votos=votos, mesa=mesa,
                mesas=[dict(id=1, data_inicio="2000-01-01", data_fim="2999-12-31")], cargos=list(cargos.values()),
                mats=[m for m in mats.values() if m["so_voto"] or ini <= m["data_apresentacao"] <= HOJE])


FONTE = "sistema"
LISTA, LINK_MATERIA, LINK_VEREADOR = [], BASE + "/materia/", BASE + "/parlamentar/"
MINIMO_SESSOES = 10  # com menos que isso registrado, a presença não é justa com ninguém: o site sai sem ela


def coletar():
    """Escolhe a fonte: planilhas da câmara, sistema da câmara ou nenhuma das duas (o site sai só com os gastos)."""
    global FONTE
    if CFG.get("fonte_legislativa") == "jlsoft":
        from jlsoft import coletar as coletar_jlsoft
        FONTE = "jlsoft"
        print("Fonte: JLSoft / Câmara Municipal de Jaú", flush=True)
        amostra = "--amostra-jlsoft" in sys.argv
        if amostra and "--testar" not in sys.argv:
            raise RuntimeError("Amostra JLSoft só pode ser usada com --testar")
        return coletar_jlsoft(HOJE, sample=amostra)
    if os.path.isdir(PLAN) and planilha("vereadores", ("nome", "partido")) is not None:
        FONTE = "planilha"
        print("Fonte: planilhas enviadas pela Câmara", flush=True)
        return coletar_planilhas()
    if not BASE or proibido():
        FONTE = "gastos"
        print("Fonte: Tribunal de Contas" + (" (o sistema da Câmara pede que robôs não leiam as páginas)" if BASE else ""), flush=True)
        return None
    if antigo():
        print("Sistema: SAPL, versão antiga", flush=True)
        return coletar_antigo()
    print("Sistema: SAPL 3.1", flush=True)
    legs = tudo("parlamentares/legislatura")
    atual = [l for l in legs if l["data_inicio"] <= HOJE <= l["data_fim"]]
    if not atual:
        sys.exit("A Câmara não cadastrou a legislatura atual: esta cidade não serve.")
    leg = atual[-1]
    ini = leg["data_inicio"]
    anos = range(int(ini[:4]), int(HOJE[:4]) + 1)
    c = dict(leg=leg, mand=tudo("parlamentares/mandato", legislatura=leg["id"]),
             parl=tudo("parlamentares/parlamentar"), fil=tudo("parlamentares/filiacao"),
             part=tudo("parlamentares/partido"), sess=tudo("sessao/sessaoplenaria", legislatura=leg["id"]),
             just=tudo("sessao/justificativaausencia"),
             tipos=tudo("materia/tipomaterialegislativa"), autores=tudo("base/autor"),
             tipoautor=tudo("base/tipoautor"), regs=tudo("sessao/registrovotacao", data_hora__gte=ini),
             votos=tudo("sessao/votoparlamentar", data_hora__gte=ini), mesa=tudo("parlamentares/composicaomesa"),
             mesas=tudo("parlamentares/mesadiretora"), cargos=tudo("parlamentares/cargomesa"),
             mats=[m for a in anos for m in tudo("materia/materialegislativa", ano=a)])
    ids = {s["id"] for s in c["sess"]}
    c["pres"] = recentes("sessao/sessaoplenariapresenca", lambda x: x["sessao_plenaria"] in ids)
    c["sess"] = [s for s in c["sess"] if s["legislatura"] == leg["id"]]
    c["mand"] = [m for m in c["mand"] if m["legislatura"] == leg["id"]]
    c["mats"] = [m for m in c["mats"] if ini <= m["data_apresentacao"] <= HOJE]
    return c


# ------------------------------------------------------------------ planilhas enviadas pela câmara
PLAN = os.path.join(RAIZ, "planilhas")
COLUNAS = dict(  # nome da coluna no robô: jeitos comuns de a câmara escrever
    nome=("nome", "vereador", "vereadora", "parlamentar", "nome do vereador", "nome parlamentar"), partido=("partido", "sigla", "legenda"),
    inicio=("inicio", "data de inicio", "posse", "inicio do mandato"), fim=("fim", "data de fim", "termino", "fim do mandato"), votos=("votos", "votacao"),
    tipo=("tipo", "especie", "tipo de documento", "proposicao", "documento"), numero=("numero", "no", "nº", "n", "num"), ano=("ano", "exercicio"),
    data=("data", "data de apresentacao", "data do protocolo", "apresentacao", "data da sessao"),
    autor=("autor", "autores", "autoria", "vereador", "vereadores"), texto=("texto", "ementa", "assunto", "descricao", "resumo"),
    resultado=("situacao", "resultado", "status", "andamento"), link=("link", "endereco", "url"),
    sessao=("sessao", "nome da sessao", "reuniao", "numero da sessao"), presenca=("presenca", "situacao", "status", "frequencia", "comparecimento"))


def planilha(nome, precisa, opcionais=()):
    """Lê planilhas/<nome>.xlsx ou .csv e devolve uma lista de linhas com os nomes de coluna do robô. None se o arquivo não existe."""
    x, c = os.path.join(PLAN, nome + ".xlsx"), os.path.join(PLAN, nome + ".csv")
    if os.path.exists(x):
        from openpyxl import load_workbook
        linhas = [list(r) for r in load_workbook(x, read_only=True, data_only=True).worksheets[0].iter_rows(values_only=True)]
    elif os.path.exists(c):
        cru = open(c, "rb").read()
        try:
            txt = cru.decode("utf-8-sig")
        except UnicodeDecodeError:
            txt = cru.decode("cp1252")
        sep = max(";,\t", key=txt.split("\n")[0].count)
        linhas = list(csv.reader(io.StringIO(txt), delimiter=sep))
    else:
        return None
    lim = lambda v: v.strftime("%d/%m/%Y") if hasattr(v, "strftime") else "" if v is None else str(int(v)) if isinstance(v, float) and v.is_integer() else str(v).strip()
    linhas = [[lim(v) for v in l] for l in linhas]
    linhas = [l for l in linhas if any(l)]
    chave = lambda v: " ".join(re.sub(r"[^a-zº ]", " ", nm(v)).split())
    for i, l in enumerate(linhas[:15]):  # o cabeçalho pode não estar na primeira linha
        cab = [chave(v) for v in l]
        onde = {k: next((cab.index(a) for a in COLUNAS[k] if a in cab), None) for k in (*precisa, *opcionais)}
        if all(onde[k] is not None for k in precisa):
            return [{k: (r[j] if j is not None and j < len(r) else "") for k, j in onde.items()} for r in linhas[i + 1:]]
    sys.exit(f"A planilha {nome} precisa destas colunas na primeira linha: {', '.join(precisa)}. Encontrei: {', '.join(linhas[0]) if linhas else 'nada'}.")


def data_iso(v, onde):
    m = re.match(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})", v) or None
    if m:
        d = (int(m[3]), int(m[2]), int(m[1]))
    else:
        m = re.match(r"(\d{4})-(\d{1,2})-(\d{1,2})", v)
        d = (int(m[1]), int(m[2]), int(m[3])) if m else None
    try:
        return datetime.date(*d).isoformat()
    except Exception:
        sys.exit(f"Data que não entendi em {onde}: \"{v}\". Use dia/mês/ano, como 05/03/2026.")


def coletar_planilhas():
    """Mesmo formato da leitura automática, para o resto do robô ser um só."""
    ver, props = planilha("vereadores", ("nome", "partido"), ("inicio", "fim", "votos")), planilha("propostas", ("tipo", "data", "autor", "texto"), ("numero", "ano", "resultado", "link"))
    pre = planilha("presencas", ("data", "nome", "presenca"), ("sessao",))
    ano0 = (int(HOJE[:4]) - 1) // 4 * 4 + 1
    ini, fim = f"{ano0}-01-01", f"{ano0 + 3}-12-31"
    ver = [v for v in ver if v["nome"]]
    ids = {" ".join(nm(v["nome"]).split()): i for i, v in enumerate(ver, 1)}
    curto = lambda k: re.sub(r"\s*[-(/].*$", "", re.sub(r"^(ver\.?|vereador|vereadora)\s+", "", k)).strip()  # "ver. fulano (pt)" vira "fulano"
    curtos = {curto(k): i for k, i in ids.items()}
    if len(ids) < len(ver):
        sys.exit("A planilha vereadores tem nome repetido. Deixe uma linha para cada vereador.")
    sem = collections.Counter()

    def quem(txt):
        """Vereadores citados num campo de autoria. Nome que não bate com a lista vai para o aviso, nunca é adivinhado."""
        out = []
        for a in re.split(r"\s*[;,\n]\s*|\s+e\s+(?=[A-ZÀ-Ú])", txt):
            k = " ".join(nm(a).split())
            i = ids.get(k) or curtos.get(curto(k))
            if i:
                out.append(i)
            elif k:
                sem[a.strip()] += 1
        return out

    tipos, mats = {}, []
    for n, x in enumerate(props, 1):
        if not x["texto"] and not x["autor"]:
            continue
        d = data_iso(x["data"], f"propostas, linha {n}")
        tipos.setdefault(x["tipo"], dict(id=x["tipo"], descricao=x["tipo"], sigla=x["tipo"]))
        num = x["numero"] if "/" in x["numero"] else f"{x['numero']}/{x['ano'] or d[:4]}" if x["numero"] else ""
        mats.append(dict(id=n, tipo=x["tipo"], codigo=f"{x['tipo']} {num}".strip(), ementa=x["texto"], data_apresentacao=d, autores=quem(x["autor"]), resultado=x["resultado"],
                         link=x["link"] if re.match(r"https?://", x["link"]) else ""))
    sess, pres, just = {}, [], []
    for n, x in enumerate(pre or [], 1):
        if not x["nome"]:
            continue
        d = data_iso(x["data"], f"presencas, linha {n}")
        k = d + "|" + x["sessao"]
        sess[k] = dict(id=k, data_inicio=d, legislatura=1)
        q, sit = quem(x["nome"]), nm(x["presenca"])
        for v in q:
            if re.match(r"(p|presente|sim|x|1|compareceu)$", sit):
                pres.append(dict(sessao_plenaria=k, parlamentar=v))
            elif "justif" in sit and not re.search(r"\b(nao|sem|in)", sit) or sit in ("j", "a", "licenca", "licenciado", "licenciada", "atestado"):
                just.append(dict(sessao_plenaria=k, parlamentar=v))
            elif not re.match(r"(f|falta|faltou|ausente|ausencia|nao|0)|.*(sem|nao|in) ?justif", sit):
                sys.exit(f"Presença que não entendi na linha {n}: \"{x['presenca']}\". Use Presente, Falta ou Justificada.")
    for a, n in sem.most_common(20):
        print(f"  autor fora da lista de vereadores: {a} ({n})", flush=True)
    if not mats:
        sys.exit("A planilha propostas está vazia.")
    ids_ = list(ids.values())
    return dict(leg=dict(id=1, data_inicio=ini, data_fim=fim),
                mand=[dict(parlamentar=i, legislatura=1, data_inicio_mandato=data_iso(v["inicio"], "vereadores") if v["inicio"] else ini,
                           data_fim_mandato=data_iso(v["fim"], "vereadores") if v["fim"] else fim, votos_recebidos=int(re.sub(r"\D", "", v["votos"]) or 0)) for i, v in enumerate(ver, 1)],
                parl=[dict(id=i, nome_completo=v["nome"], nome_parlamentar=v["nome"], ativo=True, email="", telefone="", fotografia="", cropping="") for i, v in enumerate(ver, 1)],
                fil=[dict(parlamentar=i, partido=v["partido"], data=ini, data_desfiliacao=None) for i, v in enumerate(ver, 1)],
                part=[dict(id=x, sigla=x) for x in {v["partido"] for v in ver}], sess=list(sess.values()), just=just, pres=pres, tipos=list(tipos.values()),
                autores=[dict(id=i, tipo=1, object_id=i, nome="", cargo="") for i in ids_], tipoautor=[dict(id=1, descricao="Parlamentar")], regs=[], votos=[], mesa=[], mesas=[], cargos=[],
                mats=[m for m in mats if ini <= m["data_apresentacao"] <= HOJE])


# ------------------------------------------------------------------ gastos da câmara (Tribunal de Contas de SP)
TCE = "https://transparencia.tce.sp.gov.br/api/json"


def gastos():
    """Pagamentos da câmara, mês a mês, desde o começo do mandato. Só cidades de SP (a capital não está nesta base)."""
    if CFG.get("fonte_legislativa") == "jlsoft":
        from jlsoft import gastos as gastos_jlsoft
        try:
            return gastos_jlsoft(HOJE)
        except Exception as e:
            raise RuntimeError(f"Portal da Transparência de Jaú: {e}") from e
    if CFG.get("uf") != "SP" or CFG.get("gastos") is False:
        return None
    def ler(u):
        for t in range(4):
            time.sleep(1 + 5 * t)
            try:
                return json.load(urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=120))
            except Exception as e:
                err = e
        raise RuntimeError(f"o Tribunal de Contas não respondeu: {err!r}")
    so = lambda x: re.sub(r"[^a-z]", "", nm(x))
    arq = os.path.join(SITE, "gastos.json")
    G = json.load(open(arq, encoding="utf-8")) if os.path.exists(arq) else {}
    try:
        cid = {so(m["municipio_extenso"]): m["municipio"] for m in ler(TCE + "/municipios")}
        cod = cid.get(so(CFG["cidade"])) or cid.get({"florinia": "florinea"}.get(so(CFG["cidade"]), ""))
        if not cod:
            print("  gastos: esta cidade não está na base do Tribunal de Contas de SP", flush=True)
            return None
        ano0 = (int(HOJE[:4]) - 1) // 4 * 4 + 1
        todos = [f"{a}-{m:02d}" for a in range(ano0, int(HOJE[:4]) + 1) for m in range(1, 13) if f"{a}-{m:02d}" <= HOJE[:7]]
        for ms in todos:
            if G.get(ms) and ms not in todos[-6:]:  # mês antigo já lido: não pede de novo
                continue
            linhas = [x for x in ler(f"{TCE}/despesas/{cod}/{int(ms[:4])}/{int(ms[5:])}") if re.match(r"camara mun", nm(x["orgao"])) and x["evento"] == "Valor Pago"]
            q = {}
            for x in linhas:
                doc = re.sub(r"\D", "", x["id_fornecedor"])
                pj = len(doc) == 14
                k = doc if pj else "pf"  # pessoa física entra só na soma, sem nome
                r = q.setdefault(k, [" ".join(x["nm_fornecedor"].split()) if pj else "", 0, 0, []])
                r[1] += round(float(x["vl_despesa"].replace(".", "").replace(",", ".")) * 100)
                r[2] += 1
                if not pj and x["nm_fornecedor"] not in r[3]:
                    r[3].append(x["nm_fornecedor"])
            for r in q.values():
                r[3] = len(r[3])
            if q or not G.get(ms):
                G[ms] = q
    except Exception as e:
        if not any(G.values()):
            raise
        print(f"  gastos: {e}. Fica a última leitura boa.", flush=True)
    meses = [m for m in sorted(G) if G[m]]
    if not meses:
        return None
    os.makedirs(SITE, exist_ok=True)
    json.dump(G, open(arq, "w", encoding="utf-8"), ensure_ascii=False, separators=(",", ":"))
    F, pf, prop = {}, 0, 0
    for m in meses:
        for k, (nome, v, n, _) in G[m].items():
            if k == "pf":
                pf += v
            elif re.match(r"camara (municipal|de vereadores)", nm(nome)):
                prop += v
            else:
                f = F.setdefault(k, dict(n=nome, d=k, v=0, q=0, m={}))
                f["v"] += v
                f["q"] += n
                f["m"][m] = f["m"].get(m, 0) + v
    L = sorted((f for f in F.values() if f["v"] > 0), key=lambda f: -f["v"])
    tot = {m: sum(r[1] for r in G[m].values()) for m in meses}
    print(f"  gastos: {len(meses)} meses, R$ {sum(tot.values()) / 100:,.2f} pagos até {meses[-1]}", flush=True)
    return dict(de=meses[0], ate=meses[-1], total=sum(tot.values()), meses=[[m, tot[m]] for m in meses], pf=pf, propria=prop,
                quem=[[f["n"], f["d"], f["v"], f["q"], sorted(f["m"].items())] for f in L])


# ------------------------------------------------------------------ classificação
def nm(s):
    return "".join(c for c in unicodedata.normalize("NFD", (s or "").lower()) if unicodedata.category(c) != "Mn")


HOM_M = re.compile(r"mocao de (pesar|parabeniza|congratula|aplauso|louvor|reconhecimento|agradecimento|homenagem|merito|honra|gratidao|felicita|elogio)")
HOM_T = re.compile(r"titulo (de )?cidad|titulo honor|medalha|diploma|honorific|denominac|denomina |denomina-se|da nome|institui o dia |institui a semana|institui o mes |dia municipal d|semana municipal d|calendario oficial|data comemorativa")
# "voto de pesar", "votos de congratulações": em muitas câmaras a homenagem vem dentro de um requerimento ou indicação
HOM_V = re.compile(r"\bvotos? de (\w+ )?(\w+ )?(pesar|congratula|aplauso|louvor|parabe|reconhecimento|agradecimento|homenagem|merito|gratidao|felicita|elogio|condolencia)|^\W*(mocao|votos?) de (pesar|congratula|aplauso)")
PERGUNTA = re.compile(r"informac|que informe|(vossa excelencia|prefeito|secretari[oa]) informe|informar (a esta|a camara|se |sobre |quais |quant|qual )|esclarec|convoc|convid|prestac|copia d|explicac|audiencia publica|relatorio")


def grupo(tipo, ementa):
    """b = pedido de melhoria, c = cobrança, h = homenagem, l = proposta de lei, o = outros."""
    e, tp = " ".join(nm(ementa).split()), nm(tipo)
    if tp.startswith("mocao"):
        return "c" if "apelo" in e else "h" if HOM_M.search(e) or HOM_T.search(e) or "mocao de" not in e else "o"
    if tp.startswith(("requerimento", "indicacao")) and HOM_V.search(e):
        return "h"
    if tp.startswith("requerimento"):  # em muitas câmaras o requerimento também serve para pedir obra
        return "c" if PERGUNTA.search(e) else "b"
    if HOM_T.search(e):
        return "h"
    if tp.startswith("indicacao"):
        return "b"
    return "l" if re.match(r"projeto de lei|projeto indicativo|anteprojeto|proposta de emenda|emenda|substitutivo", tp) and "impositiva" not in tp else "o"


PRE = r"(?:Povoado|Localidade|Comunidade|Assentamento|Distrito|Sítio|Bairro|Jardim|Jd\.?|Parque|Pq\.?|Vila|Residencial|Res\.|Chácaras?|Chacaras?|Loteamento|Núcleo|Conjunto Habitacional|Condomínio|Recanto|Remanso|Nova|Novo)"
W = r"(?:[A-ZÁÉÍÓÚÂÊÔÃÕÇ][\wáéíóúâêôãõçÁÉÍÓÚÂÊÔÃÕÇ'’]*|I{1,3}|IV|V|\d{1,2})"
RX_BAIRRO = re.compile(rf"\b((?i:{PRE}))\s+({W}(?:\s+(?:(?i:de|da|do|dos|das|e)\s+)?{W}){{0,3}})")
ALIAS = {"jd": "Jardim", "jd.": "Jardim", "pq": "Parque", "pq.": "Parque", "res.": "Residencial",
         "povoado": "Povoado", "localidade": "Localidade", "comunidade": "Comunidade", "assentamento": "Assentamento",
         "distrito": "Distrito", "bairro": "Bairro", "vila": "Vila", "chacaras": "Chácaras", "chacara": "Chácara"}


# Assunto de cada proposta, pelas palavras do texto oficial (a primeira regra que casar vale).
ASSUNTOS = [
    ("luz", r"iluminac|lampada|luminaria|poste|\bled\b"),
    ("tra", r"quebra[- ]?mola|redutor de velocidade"),
    ("asf", r"estrada|calcamento|passagem molhada|tapa[- ]buraco|buraco|asfalt|recape|pavimenta"),
    ("tra", r"sinalizac|lombada|transito|semaforo|faixa de pedestre|redutor|rotatoria|estacionamento|placa"),
    ("agu", r"esgoto|vazamento|drenagem|alagamento|enchente|agua|bueiro|boca de lobo|galeria pluvial"),
    ("lim", r"rocag|limpeza|capina|poda|mato|entulho|cata[- ]bagulho|arvore|descarte"),
    ("cal", r"calcada|passeio publico|sarjet|meio[- ]fio|guia"),
    ("laz", r"praca|playground|academia ao ar livre|parque|quadra|campo de futebol|area de lazer"),
    ("sau", r"\bubs\b|saude|medic|hospital|\bupa\b|dengue|vacina"),
    ("edu", r"escola|emei|emef|emeb|creche|aluno|educac"),
    ("seg", r"seguranca|guarda municipal|ronda|camera|policia|monitoramento"),
    ("bus", r"onibus|transporte publico|transporte coletivo"),
]
ASSUNTOS = [(k, re.compile(rx)) for k, rx in ASSUNTOS]
HOMENAGENS = [("pes", r"pesar"), ("tit", r"titulo|medalha|diploma|honor"), ("nom", r"denomina|da nome"),
              ("dat", r"institui o dia|institui a semana|dia municipal|semana municipal|calendario|data comemorativa|institui o mes"),
              ("par", r".")]
HOMENAGENS = [(k, re.compile(rx)) for k, rx in HOMENAGENS]


def assunto(c, texto):
    e = nm(texto)
    regras = ASSUNTOS if c in "bc" else HOMENAGENS if c == "h" else []
    return next((k for k, rx in regras if rx.search(e)), "")


RX_RUA = re.compile(rf"\b(Rua|R\.|Avenida|Av\.?|Estrada|Travessa|Alameda|Viela)\s+({W}(?:\s+(?:(?:de|da|do|dos|das|e)\s+)?{W}){{0,5}})")
TIPO_VIA = {"r.": "Rua", "av": "Avenida", "av.": "Avenida"}
CORTE_RUA = re.compile(r"\s+(?:Jardim|Jd\.?|Parque|Pq\.?|Vila|Residencial|Loteamento|Bairro|Remanso|Nova|Novo|Chácaras?|Condomínio|Recanto|Núcleo)\b.*$")


def rua(texto):
    """Primeira rua citada no texto, com nome padronizado, ou None."""
    m = RX_RUA.search(texto)
    if not m:
        return None
    nome = CORTE_RUA.sub("", m.group(2)).strip()
    if len(nome) < 3 or nome.isdigit():
        return None
    return TIPO_VIA.get(m.group(1).lower(), m.group(1)) + " " + nome


# ------------------------------------------------------------------ montagem
def titulo(s):
    """NOME EM CAIXA ALTA vira Nome em Caixa Alta."""
    s = " ".join((s or "").split())
    if not s.isupper():
        return s
    return " ".join(p if len(p) == 2 and p[1] == "." else p.lower() if p.lower() in ("de", "da", "do", "dos", "das", "e")
                    else p.capitalize() for p in s.split())


def lugar(mt):
    """Nome do bairro ou povoado, sem o que vem grudado depois dele."""
    return (ALIAS.get(mt.group(1).lower(), mt.group(1).capitalize()) + " " + re.sub(r"(?i)\s+zona (rural|urbana).*$", "", titulo(mt.group(2)))).strip()


def foto(p):
    """Baixa a foto oficial uma vez e guarda pequena. Sem foto, o site mostra as iniciais."""
    dest = os.path.join(SITE, "fotos", f"{p['id']}.jpg")
    if os.path.exists(dest):
        return 1
    if not p.get("fotografia"):
        return 0
    try:
        from PIL import Image, ImageOps
        im = Image.open(io.BytesIO(abrir(p["fotografia"].replace("http://", "https://"), 2)))
        corte = [int(x) for x in (p.get("cropping") or "").split(",") if x.strip().isdigit()]
        if len(corte) == 4 and corte[2] > corte[0] and corte[3] > corte[1]:
            im = im.crop(corte)
        else:
            im = ImageOps.exif_transpose(im)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        ImageOps.fit(im.convert("RGB"), (320, 320), centering=(.5, .25)).save(dest, quality=86)
        return 1
    except Exception as e:
        print(f"  sem foto de {p['nome_parlamentar']}: {e}", flush=True)
        return 0


def montar(c):
    ini = c["leg"]["data_inicio"]
    parl = {p["id"]: p for p in c["parl"]}
    sigla = {p["id"]: p["sigla"] for p in c["part"]}
    tipos = {t["id"]: t for t in c["tipos"]}

    # mandato: quem está ou esteve no cargo nesta legislatura (o mesmo nome pode ter mais de um período)
    per = collections.defaultdict(list)
    for m in c["mand"]:
        per[m["parlamentar"]].append((m["data_inicio_mandato"] or ini, m["data_fim_mandato"] or "9999", m))
    no_cargo = lambda pid, d: any(a <= d <= b for a, b, _ in per[pid])

    # sessão em que ninguém tem presença registrada: o dado não existe, não é falta
    pres = collections.defaultdict(set)
    for x in c["pres"]:
        pres[x["sessao_plenaria"]].add(x["parlamentar"])
    just = {(x["sessao_plenaria"], x["parlamentar"]) for x in c["just"]}
    passadas = [s for s in c["sess"] if s["data_inicio"] <= HOJE]
    valid = sorted((s for s in passadas if pres[s["id"]]), key=lambda s: (s["data_inicio"], s["id"]))
    semreg = [s for s in passadas if not pres[s["id"]]]
    presentes = {p for s in valid for p in pres[s["id"]]}
    sempres = len(valid) < MINIMO_SESSOES
    if sempres:
        print(f"  só {len(valid)} sessões com presença registrada: o site sai sem a parte de faltas", flush=True)
        valid, semreg = [], []

    reg = {r["id"]: r for r in c["regs"]}
    mat = {m["id"]: m for m in c["mats"]}
    vot = collections.defaultdict(dict)
    for v in c["votos"]:
        if v["votacao"] in reg and reg[v["votacao"]]["materia"] in mat and v["voto"] in ("Sim", "Não", "Abstenção"):
            vot[v["votacao"]][v["parlamentar"]] = v["voto"]
    unan = sum(1 for x in vot.values() if len(set(x.values())) == 1)
    cod = lambda m: m.get("codigo") or f"{tipos[m['tipo']]['sigla']} {m['numero']}/{m['ano']}"

    mesa_atual = [m["id"] for m in c["mesas"] if (m.get("data_inicio") or "9") <= HOJE <= (m.get("data_fim") or "0")]
    cargo = {x["id"]: x["descricao"] for x in c["cargos"]}
    mesa = {x["parlamentar"]: cargo.get(x["cargo"], "") for x in c["mesa"] if x["mesa_diretora"] in mesa_atual}

    V = []
    for pid, ps in per.items():
        p = parl[pid]
        # cadastro duplicado: inativo e sem uma única presença não vira crachá
        if pid not in presentes and not p["ativo"]:
            print(f"  ignorado (cadastro inativo, sem presença): {p['nome_parlamentar']}", flush=True)
            continue
        fs = sorted((f for f in c["fil"] if f["parlamentar"] == pid),
                    key=lambda f: (f["data_desfiliacao"] is None, f["data"] or ""))
        fr = collections.Counter("P" if pid in pres[s["id"]] else "A" if (s["id"], pid) in just else "F"
                                 for s in valid if no_cargo(pid, s["data_inicio"]))
        meus = [(k, v[pid]) for k, v in vot.items() if pid in v]
        vc = collections.Counter(x for _, x in meus)
        naos = []
        for k, x in meus:
            if x != "Sim":
                m = mat[reg[k]["materia"]]
                naos.append(dict(t=cod(m), d=(reg[k]["data_hora"] or m["data_apresentacao"])[:10], e=m["ementa"][:300],
                                 u=f"{LINK_MATERIA}{m['id']}", v="nao" if x == "Não" else "abstencao", a=""))
        naos.sort(key=lambda x: x["d"], reverse=True)
        nome = titulo(p["nome_parlamentar"])
        V.append(dict(id=str(pid), nome=titulo(p["nome_completo"]), ap=CFG.get("apelidos", {}).get(nome, nome),
                      part=sigla.get(fs[-1]["partido"], "?") if fs else "?", votos=ps[0][2]["votos_recebidos"] or 0,
                      ini=min(a for a, _, _ in ps), mesa=mesa.get(pid, ""), P=fr["P"], A=fr["A"], F=fr["F"],
                      email=(p.get("email") or "").strip(), tel=(p.get("telefone") or "").strip(), whats="",
                      vs=vc["Sim"], vn=vc["Não"], va=vc["Abstenção"], naos=naos, cat={k: 0 for k in "bchlo"},
                      foto=foto(p), url=p.get("url", "") if FONTE == "jlsoft" else f"{LINK_VEREADOR}{pid}" if FONTE == "sistema" else ""))
    V.sort(key=lambda x: nm(x["ap"]))
    idx = {int(v["id"]): n for n, v in enumerate(V)}

    # autoria: vereador entra na conta de cada um; Prefeitura, Mesa e comissões são contadas à parte
    tipo_parl = {t["id"] for t in c["tipoautor"] if "parlamentar" in nm(t["descricao"]) and "bancada" not in nm(t["descricao"])}
    aut = {a["id"]: a for a in c["autores"]}
    L, fora = [], collections.Counter()
    for m in c["mats"]:
        if m.get("so_voto"):  # só serviu para dar nome a uma votação
            continue
        quem = [aut[a] for a in m["autores"] if a in aut]
        a_ = sorted({idx[a["object_id"]] for a in quem if a["tipo"] in tipo_parl and a["object_id"] in idx})
        if not a_:
            txt = nm(" ".join((a["nome"] or "") + " " + (a["cargo"] or "") for a in quem))
            fora["prefeitura" if re.search(r"prefeit|executivo", txt) else "outros"] += 1
            continue
        g = grupo(tipos[m["tipo"]]["descricao"], m["ementa"])
        e = " ".join(re.sub(r"^[\s•*\-–“\"']+", "", m["ementa"]).split())
        L.append(dict(i=str(m["id"]), t=cod(m), e=e, d=m["data_apresentacao"].replace("-", ""), c=g,
                      th=assunto(g, e), r=m.get("resultado") or "", a=a_, m=0 if m.get("emenda") or FONTE != "sistema" else 1, u=m.get("link") or ""))
    L.sort(key=lambda x: x["d"], reverse=True)
    for it in L:
        for a in it["a"]:
            V[a]["cat"][it["c"]] += 1

    # pedidos repetidos: mesma rua + mesmo assunto, em 3 datas ou mais
    grupos = collections.defaultdict(list)
    for n, it in enumerate(L):
        r_ = rua(it["e"]) if it["c"] == "b" and it["th"] else None
        if r_:
            grupos[(nm(r_), it["th"])].append((n, r_))
    rep_ = []
    for (_, th), lst in grupos.items():
        datas = sorted({L[n]["d"] for n, _ in lst})
        if len(datas) >= 3:
            rep_.append(dict(r=collections.Counter(r for _, r in lst).most_common(1)[0][0], b="", th=th, n=len(lst),
                             a=len({a for n, _ in lst for a in L[n]["a"]}), d0=datas[0], d1=datas[-1], ids=[n for n, _ in lst]))
    rep_.sort(key=lambda x: (-x["n"], x["r"]))

    bc, disp = collections.Counter(), {}
    for it in L:
        for k, nome in {nm(lugar(mt)): lugar(mt) for mt in RX_BAIRRO.finditer(it["e"])}.items():
            bc[k] += 1
            disp.setdefault(k, nome)
    minimo = 8 if len(L) > 3000 else 3 if len(L) > 300 else 1
    top = [(disp[k], n) for k, n in bc.most_common(200) if n >= minimo]

    pub = {k: CFG.get(k, "") for k in ("nome_do_site", "frase", "cidade", "uf", "endereco_do_site", "responsavel", "satira")}
    D = dict(cfg={**pub, "base": BASE, "lm": LINK_MATERIA, "fonte": FONTE}, sempres=sempres, ger=HOJE, gerh=AGORA.isoformat(timespec="minutes"), posse=ini, rep=rep_[:300],
             ult=valid[-1]["data_inicio"] if valid else "", sess=[dict(d=s["data_inicio"]) for s in valid],
             semreg=[dict(d=s["data_inicio"]) for s in semreg], semjust=not just, nvot=len(vot), unan=unan, v=V, fora=dict(fora),
             items=[[it["i"], it["t"], it["e"], it["d"], it["c"], it["r"], it["a"], it["m"], it["th"], *([it["u"]] if it["u"] else [])] for it in L],
             catot=dict(collections.Counter(it["c"] for it in L)), bairros=[b for b, _ in top], bairrosn=[n for _, n in top],
             sal=dict(v=CFG.get("salario_mensal") or 0, lei=CFG.get("lei_do_salario", ""), u=CFG.get("link_da_lei", ""), obs=CFG.get("obs_salario", "")))
    if FONTE == "jlsoft":
        D["enviado"] = max((it["d"] for it in L), default="")
    if FONTE == "planilha":
        D["enviado"] = max(it["d"] for it in L) if L else ""
    resumo = dict(data=HOJE, vereadores=len(V), propostas=len(L), sessoes=len(valid), votacoes=len(vot), ultima_sessao=D["ult"])
    return D, resumo


def montar_gastos():
    """Site só com os gastos, para quando a câmara não abriu os dados."""
    ini = f"{(int(HOJE[:4]) - 1) // 4 * 4 + 1}-01-01"
    pub = {k: CFG.get(k, "") for k in ("nome_do_site", "frase", "cidade", "uf", "endereco_do_site", "responsavel", "satira")}
    D = dict(cfg={**pub, "base": BASE, "fonte": FONTE}, sempres=True, ger=HOJE, gerh=AGORA.isoformat(timespec="minutes"), posse=ini, rep=[], ult="", sess=[], semreg=[],
             semjust=True, nvot=0, unan=0, v=[], fora={}, items=[], catot={}, bairros=[], bairrosn=[], sal=dict(v=0, lei="", u="", obs=""))
    return D, dict(data=HOJE, vereadores=0, propostas=0, sessoes=0, votacoes=0, ultima_sessao="")


def nota(r):
    """A cidade serve? As duas primeiras perguntas são obrigatórias."""
    ok = [("vereadores cadastrados", r["vereadores"] >= 9), ("propostas com autor", r["propostas"] >= 20),
          ("sessões com presença (sem isso, o site sai sem a parte de faltas)", r["sessoes"] >= MINIMO_SESSOES), ("votos nominais (bom ter, não é obrigatório)", r["votacoes"] >= 1)]
    for t, v in ok:
        print(("  SIM  " if v else "  NÃO  ") + t)
    print("RESULTADO:", "esta cidade SERVE." if all(v for _, v in ok[:2]) else "esta cidade ainda NÃO serve.")


def conferir(D, novo):
    """Trava de segurança: se algo estiver estranho, para aqui e nada é publicado."""
    erros = []
    if FONTE == "gastos" and not D.get("gastos"):
        erros.append("a Câmara não permite a leitura do sistema dela e não há gastos publicados para esta cidade")
    if FONTE != "gastos" and novo["vereadores"] < 9:
        erros.append(f"só {novo['vereadores']} vereadores (o mínimo por lei é 9)")
    if FONTE == "jlsoft" and not D.get("gastos"):
        erros.append("a fonte oficial de pagamentos não foi validada")
    if FONTE != "gastos" and not novo["propostas"]:
        erros.append("nenhuma proposta com autor")
    aceitar = os.environ.get("ACEITAR_QUEDA", "").lower() == "true"
    arq = os.path.join(SITE, "resumo.json")
    if os.path.exists(arq):
        ant = json.load(open(arq))
        for k in ("propostas", "sessoes", "votacoes"):
            if novo[k] < ant[k] * .98 - 1:
                msg = f"{k} caiu de {ant[k]} para {novo[k]}"
                print("QUEDA ACEITA NA MÃO:", msg) if aceitar else erros.append(msg)
    if erros:
        sys.exit("COLETA REJEITADA, site mantido como estava:\n - " + "\n - ".join(erros) +
                 "\nSe a Câmara apagou esses dados de verdade: Actions > Atualizar o site > Run workflow, marcando \"aceitar queda\".")


def gastos_anteriores():
    """Ultimos gastos ja validados e publicados, para o portal financeiro
    fora do ar nao congelar tambem a parte legislativa do site."""
    arq = os.path.join(SITE, "dados.js")
    try:
        texto = open(arq, encoding="utf-8").read().strip()
        if texto.startswith("window.RX="):
            texto = texto[len("window.RX="):]
        if texto.endswith(";"):
            texto = texto[:-1]
        anterior = json.loads(texto)
        financeiro = anterior.get("gastos")
    except Exception:
        return None
    if not isinstance(financeiro, dict):
        return None
    if not financeiro.get("ate") or not financeiro.get("meses") or not financeiro.get("quem"):
        return None
    financeiro = dict(financeiro)
    financeiro["desatualizado"] = True
    financeiro["validado_em"] = anterior.get("ger", "")
    return financeiro


def coletar_montar():
    # Pagamentos sao validados primeiro. Se o portal financeiro estiver fora
    # do ar mesmo apos as novas tentativas, publica a parte legislativa com
    # os ultimos gastos validados, marcados como desatualizados.
    financeiro_primeiro = CFG.get("fonte_legislativa") == "jlsoft" and "--amostra-jlsoft" not in sys.argv
    financeiro = None
    if financeiro_primeiro:
        try:
            financeiro = gastos()
        except RuntimeError as e:
            financeiro = gastos_anteriores()
            if not financeiro:
                raise
            print(f"  gastos: {e}. Publicando com os ultimos gastos validados "
                  f"(ate {financeiro['ate']}, validados em {financeiro['validado_em']}).", flush=True)
    if financeiro_primeiro and not financeiro:
        raise RuntimeError("A fonte oficial de pagamentos nao foi validada")
    dados = coletar()
    D, resumo = montar(dados) if dados else montar_gastos()
    if not financeiro_primeiro:
        try:
            financeiro = gastos()
        except RuntimeError as e:
            print(f"  gastos: {e}", flush=True)
    D["gastos"] = financeiro
    resumo["gastos_ate"] = financeiro["ate"] if financeiro else ""
    return D, resumo


if __name__ == "__main__":
    print(f"Lendo {BASE or CFG['cidade']}", flush=True)
    try:
        D, resumo = coletar_montar()
    except RuntimeError as e:
        sys.exit(f"COLETA REJEITADA, site mantido como estava: {e}")
    print(resumo)
    if FONTE != "gastos":
        nota(resumo)
    print(f"Tempo de coleta: {round((time.time() - INICIO) / 60)} min, {LEITURAS} leituras", flush=True)
    if "--amostra-jlsoft" not in sys.argv:
        conferir(D, resumo)
    if "--testar" not in sys.argv:
        os.makedirs(SITE, exist_ok=True)
        s = json.dumps(D, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
        open(os.path.join(SITE, "dados.js"), "w", encoding="utf-8").write("window.RX=" + s + ";")
        json.dump(resumo, open(os.path.join(SITE, "resumo.json"), "w"), ensure_ascii=False, indent=1)
        print("PUBLICADO.")

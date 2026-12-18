import streamlit as st
import pandas as pd
import plotly.express as px
import json
import gzip
from pathlib import Path
from datetime import timedelta

# =====================================================
# CONFIGURAÇÃO
# =====================================================

st.set_page_config(
    page_title="Dashboard de Observabilidade",
    page_icon="📊",
    layout="wide"
)

st.title("📊 Dashboard de Observabilidade")
st.caption("Análise de tráfego, desempenho, segurança e receita de um e-commerce")

# =====================================================
# LEITURA DOS ARQUIVOS
# =====================================================

DATA_DIR = Path("data")


def ler_arquivo(nome, conteudo):
    """Lê arquivos JSONL ou JSONL.GZ e retorna uma lista de eventos."""

    try:
        if nome.lower().endswith(".gz") or conteudo[:2] == b"\x1f\x8b":
            conteudo = gzip.decompress(conteudo)

        texto = conteudo.decode("utf-8")
        registros = []

        for numero, linha in enumerate(texto.splitlines(), start=1):
            if not linha.strip():
                continue

            try:
                registros.append(json.loads(linha))
            except json.JSONDecodeError:
                continue

        return registros

    except Exception as erro:
        st.warning(f"Não foi possível ler {nome}: {erro}")
        return []


@st.cache_data(show_spinner="Carregando e processando os logs...")
def carregar_dados(arquivos):
    registros = []

    for nome, conteudo in arquivos:
        registros.extend(ler_arquivo(nome, conteudo))

    if not registros:
        return pd.DataFrame()

    df = pd.DataFrame(registros)

    # Normalização dos campos
    campos = [
        "timestamp", "level", "service", "environment", "host",
        "trace_id", "span_id", "parent_span_id", "client_ip",
        "country", "user_agent", "method", "route", "status",
        "duration_ms", "user_id", "event", "order_id",
        "order_value", "dataset_id"
    ]

    for campo in campos:
        if campo not in df.columns:
            df[campo] = None

    # Conversão de datas para UTC
    df["timestamp"] = pd.to_datetime(
        df["timestamp"],
        utc=True,
        errors="coerce"
    )

    # Conversão numérica
    df["status"] = pd.to_numeric(df["status"], errors="coerce")
    df["duration_ms"] = pd.to_numeric(
        df["duration_ms"], errors="coerce"
    )
    df["order_value"] = pd.to_numeric(
        df["order_value"], errors="coerce"
    )

    # Remover registros sem data válida
    df = df.dropna(subset=["timestamp"]).copy()

    # Padronizar textos
    for campo in ["service", "event", "route", "level",
                  "client_ip", "country", "method"]:
        df[campo] = df[campo].fillna("Não informado").astype(str)

    df["status"] = df["status"].astype("Int64")

    return df


# =====================================================
# LOCALIZAÇÃO DOS ARQUIVOS
# =====================================================

arquivos = []

if DATA_DIR.exists():
    for caminho in DATA_DIR.glob("*"):
        if caminho.is_file() and (
            caminho.name.endswith(".jsonl")
            or caminho.name.endswith(".jsonl.gz")
        ):
            arquivos.append((caminho.name, caminho.read_bytes()))

# Também permite enviar arquivos pela interface
with st.sidebar:
    st.header("📁 Dados")

    uploads = st.file_uploader(
        "Enviar arquivos de logs",
        type=["jsonl", "gz"],
        accept_multiple_files=True
    )

    if uploads:
        for arquivo in uploads:
            arquivos.append((arquivo.name, arquivo.getvalue()))

    st.caption("Arquivos locais são carregados da pasta data/.")

if not arquivos:
    st.warning(
        "Nenhum arquivo de log encontrado. "
        "Coloque os arquivos JSONL ou JSONL.GZ na pasta data "
        "ou envie-os pelo menu lateral."
    )
    st.code(
        "dashboard/\n"
        "├── app.py\n"
        "├── requirements.txt\n"
        "└── data/\n"
        "    └── ecommerce.jsonl.gz"
    )
    st.stop()

df_original = carregar_dados(tuple(arquivos))

if df_original.empty:
    st.error("Não foram encontrados registros válidos nos arquivos.")
    st.stop()

# =====================================================
# FILTROS GLOBAIS
# =====================================================

with st.sidebar:
    st.divider()
    st.header("🔎 Filtros")

    data_min = df_original["timestamp"].min().date()
    data_max = df_original["timestamp"].max().date()

    periodo = st.date_input(
        "Período",
        value=(data_min, data_max),
        min_value=data_min,
        max_value=data_max
    )

    servicos = sorted(df_original["service"].unique())

    servico = st.selectbox(
        "Serviço",
        ["Todos"] + servicos
    )

    status_disponiveis = sorted(
        df_original["status"].dropna().astype(int).unique().tolist()
    )

    status_selecionado = st.selectbox(
        "Código HTTP",
        ["Todos"] + status_disponiveis
    )

# Aplicar filtros
df = df_original.copy()

if isinstance(periodo, (tuple, list)) and len(periodo) == 2:
    inicio, fim = periodo

    df = df[
        (df["timestamp"].dt.date >= inicio) &
        (df["timestamp"].dt.date <= fim)
    ]

if servico != "Todos":
    df = df[df["service"] == servico]

if status_selecionado != "Todos":
    df = df[df["status"] == status_selecionado]

if df.empty:
    st.warning("Nenhum registro encontrado com os filtros selecionados.")
    st.stop()

st.sidebar.divider()
st.sidebar.caption(f"Registros carregados: {len(df_original):,}")
st.sidebar.caption(f"Registros filtrados: {len(df):,}")
st.sidebar.caption("Horários apresentados em UTC.")

# =====================================================
# FUNÇÕES AUXILIARES
# =====================================================

def formatar_reais(valor):
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def formatar_percentual(valor):
    return f"{valor:.2f}%".replace(".", ",")


def mostrar_grafico(fig):
    st.plotly_chart(fig, use_container_width=True)


def obter_intervalo(df):
    duracao = (
        df["timestamp"].max() - df["timestamp"].min()
    )

    if duracao <= timedelta(days=2):
        return "15min"
    elif duracao <= timedelta(days=14):
        return "1h"
    return "1D"


def gerar_incidentes(dados):
    incidentes = []

    # Incidentes de erro HTTP 5xx
    erros_5xx = dados[dados["status"] >= 500]

    if not erros_5xx.empty:
        por_servico = erros_5xx.groupby("service")

        for nome, grupo in por_servico:
            if len(grupo) >= 3:
                incidentes.append({
                    "Tipo": "Erros HTTP 5xx",
                    "Horário": grupo["timestamp"].max(),
                    "Serviço": nome,
                    "Descrição": "Concentração de erros no serviço.",
                    "Ocorrências": len(grupo),
                    "Severidade": "Alta"
                })

    # Falhas de autenticação
    texto_evento = dados["event"].str.lower()
    texto_rota = dados["route"].str.lower()

    termos_auth = r"auth|login|authentication"
    termos_falha = r"fail|failed|failure|invalid|denied|unauthorized"

    falhas_auth = dados[
        (
            texto_evento.str.contains(termos_auth, regex=True, na=False)
            & texto_evento.str.contains(termos_falha, regex=True, na=False)
        )
        | (dados["status"].isin([401, 403]))
        | (
            texto_rota.str.contains(r"login|auth", regex=True, na=False)
            & dados["status"].isin([400, 401, 403])
        )
    ]

    for ip, grupo in falhas_auth.groupby("client_ip"):
        if ip != "Não informado" and len(grupo) >= 3:
            incidentes.append({
                "Tipo": "Falhas de autenticação",
                "Horário": grupo["timestamp"].max(),
                "Serviço": grupo["service"].mode().iloc[0],
                "Descrição": f"IP {ip} apresentou falhas repetidas.",
                "Ocorrências": len(grupo),
                "Severidade": "Média"
            })

    return pd.DataFrame(incidentes)


# =====================================================
# MENU
# =====================================================

with st.sidebar:
    st.divider()

    pagina = st.radio(
        "Navegação",
        [
            "01 - Tráfego e erros",
            "02 - Desempenho",
            "03 - Segurança e transações",
            "04 - Receita e relatórios"
        ]
    )

# =====================================================
# 01 - TRÁFEGO E ERROS
# =====================================================

if pagina == "01 - Tráfego e erros":

    st.header("01 - Tráfego e erros")
    st.write("Volume de requisições e disponibilidade dos serviços.")

    requisicoes = df[
        df["status"].notna()
        | (df["method"] != "Não informado")
        | (df["route"] != "Não informado")
    ]

    total_eventos = len(df)
    total_requisicoes = len(requisicoes)

    erros_4xx = requisicoes[
        requisicoes["status"].between(400, 499)
    ]

    erros_5xx = requisicoes[
        requisicoes["status"].between(500, 599)
    ]

    total_erros = len(erros_4xx) + len(erros_5xx)

    sucessos = requisicoes[
        requisicoes["status"].between(200, 399)
    ]

    taxa_erros = (
        total_erros / total_requisicoes * 100
        if total_requisicoes else 0
    )

    c1, c2, c3, c4 = st.columns(4)

    c1.metric("Total de eventos", f"{total_eventos:,}")
    c2.metric("Requisições", f"{total_requisicoes:,}")
    c3.metric("Erros HTTP", f"{total_erros:,}")
    c4.metric("Taxa de erros", formatar_percentual(taxa_erros))

    st.divider()

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Requisições por serviço")

        dados_servico = (
            requisicoes.groupby("service")
            .size()
            .reset_index(name="Quantidade")
        )

        if not dados_servico.empty:
            fig = px.bar(
                dados_servico,
                x="service",
                y="Quantidade",
                color="service",
                title="Volume por serviço"
            )
            fig.update_layout(showlegend=False)
            mostrar_grafico(fig)
        else:
            st.info("Sem dados de requisições.")

    with col2:
        st.subheader("Distribuição dos códigos HTTP")

        codigos = (
            requisicoes["status"]
            .dropna()
            .astype(int)
            .astype(str)
            .value_counts()
            .reset_index()
        )

        if not codigos.empty:
            codigos.columns = ["Status", "Quantidade"]

            fig = px.pie(
                codigos,
                names="Status",
                values="Quantidade",
                hole=0.4,
                title="Códigos HTTP"
            )
            mostrar_grafico(fig)
        else:
            st.info("Sem códigos HTTP disponíveis.")

    st.divider()

    st.subheader("Tráfego ao longo do tempo")

    if not requisicoes.empty:
        intervalo = obter_intervalo(requisicoes)

        trafego = requisicoes.copy()
        trafego["Horário"] = trafego["timestamp"].dt.floor(intervalo)

        trafego["Resultado"] = "Outros"

        trafego.loc[
            trafego["status"].between(200, 399),
            "Resultado"
        ] = "Sucesso"

        trafego.loc[
            trafego["status"] >= 400,
            "Resultado"
        ] = "Erro"

        trafego_agrupado = (
            trafego.groupby(["Horário", "Resultado"])
            .size()
            .reset_index(name="Requisições")
        )

        fig = px.line(
            trafego_agrupado,
            x="Horário",
            y="Requisições",
            color="Resultado",
            markers=True,
            title="Requisições por período"
        )

        mostrar_grafico(fig)

        st.subheader("Resumo dos erros")

        e1, e2, e3 = st.columns(3)
        e1.metric("Erros 4xx", f"{len(erros_4xx):,}")
        e2.metric("Erros 5xx", f"{len(erros_5xx):,}")
        e3.metric("Sucessos HTTP", f"{len(sucessos):,}")

# =====================================================
# 02 - DESEMPENHO
# =====================================================

elif pagina == "02 - Desempenho":

    st.header("02 - Latência por serviço")
    st.write("Análise de desempenho e identificação de lentidão.")

    # Eventos de conclusão e duração válida
    latencia = df[
        (~df["event"].isin([
            "checkout_received",
            "checkout_started"
        ]))
        & (df["duration_ms"] > 0)
        & (df["duration_ms"].notna())
    ].copy()

    if latencia.empty:
        st.warning("Não existem registros com duração válida.")
        st.stop()

    p50 = latencia["duration_ms"].quantile(0.50)
    p95 = latencia["duration_ms"].quantile(0.95)
    p99 = latencia["duration_ms"].quantile(0.99)

    media = latencia["duration_ms"].mean()

    c1, c2, c3, c4 = st.columns(4)

    c1.metric("Latência média", f"{media:.2f} ms")
    c2.metric("P50", f"{p50:.2f} ms")
    c3.metric("P95", f"{p95:.2f} ms")
    c4.metric("P99", f"{p99:.2f} ms")

    st.divider()

    st.subheader("Latência por serviço")

    desempenho = (
        latencia.groupby("service")["duration_ms"]
        .agg(
            Média="mean",
            P50=lambda x: x.quantile(0.50),
            P95=lambda x: x.quantile(0.95),
            P99=lambda x: x.quantile(0.99)
        )
        .reset_index()
    )

    st.dataframe(
        desempenho.round(2),
        use_container_width=True,
        hide_index=True
    )

    fig = px.bar(
        desempenho,
        x="service",
        y=["P50", "P95", "P99"],
        barmode="group",
        title="Comparação dos percentis por serviço",
        labels={
            "service": "Serviço",
            "value": "Latência (ms)",
            "variable": "Percentil"
        }
    )

    mostrar_grafico(fig)

    st.divider()

    st.subheader("Evolução da latência")

    intervalo = obter_intervalo(latencia)

    latencia["Horário"] = latencia["timestamp"].dt.floor(intervalo)

    evolucao = (
        latencia.groupby("Horário")["duration_ms"]
        .agg(
            P50=lambda x: x.quantile(0.50),
            P95=lambda x: x.quantile(0.95),
            P99=lambda x: x.quantile(0.99)
        )
        .reset_index()
        .melt(
            id_vars="Horário",
            var_name="Percentil",
            value_name="Latência (ms)"
        )
    )

    fig = px.line(
        evolucao,
        x="Horário",
        y="Latência (ms)",
        color="Percentil",
        markers=True,
        title="Latência ao longo do tempo"
    )

    mostrar_grafico(fig)

    st.divider()

    st.subheader("Serviços com maior latência")

    p95_servicos = desempenho.sort_values(
        "P95",
        ascending=False
    )

    st.dataframe(
        p95_servicos[["service", "P95", "P99"]],
        use_container_width=True,
        hide_index=True
    )

    if len(p95_servicos) > 0:
        pior = p95_servicos.iloc[0]

        st.warning(
            f"Serviço com maior P95: **{pior['service']}** "
            f"({pior['P95']:.2f} ms)."
        )

# =====================================================
# 03 - SEGURANÇA E TRANSAÇÕES
# =====================================================

elif pagina == "03 - Segurança e transações":

    st.header("03 - Transações e segurança")
    st.write("Rastreamento de transações e identificação de padrões suspeitos.")

    st.subheader("Rastreamento por trace_id")

    trace_pesquisa = st.text_input(
        "Digite o trace_id da transação:"
    ).strip()

    if trace_pesquisa:
        transacao = df[
            df["trace_id"].astype(str) == trace_pesquisa
        ].sort_values("timestamp")

        if not transacao.empty:

            st.success(
                f"{len(transacao)} evento(s) encontrado(s)."
            )

            colunas_trace = [
                "timestamp",
                "service",
                "event",
                "method",
                "route",
                "status",
                "duration_ms",
                "span_id",
                "parent_span_id"
            ]

            st.dataframe(
                transacao[colunas_trace],
                use_container_width=True,
                hide_index=True
            )

        else:
            st.warning("Nenhuma transação encontrada com esse trace_id.")

    st.divider()

    # Falhas HTTP
    falhas = df[df["status"] >= 400].copy()

    # Identificação de falhas de autenticação
    texto_evento = df["event"].str.lower()
    texto_rota = df["route"].str.lower()

    falhas_auth = df[
        (
            texto_evento.str.contains(
                r"auth|login|authentication",
                regex=True,
                na=False
            )
            & texto_evento.str.contains(
                r"fail|failed|failure|invalid|denied",
                regex=True,
                na=False
            )
        )
        | df["status"].isin([401, 403])
        | (
            texto_rota.str.contains(
                r"login|auth",
                regex=True,
                na=False
            )
            & df["status"].isin([400, 401, 403])
        )
    ].copy()

    c1, c2, c3 = st.columns(3)

    c1.metric("Total de falhas HTTP", len(falhas))
    c2.metric("Falhas de autenticação", len(falhas_auth))
    c3.metric(
        "IPs com falhas",
        falhas["client_ip"].nunique()
    )

    st.divider()

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("IPs com mais falhas")

        ips = (
            falhas.groupby("client_ip")
            .size()
            .reset_index(name="Falhas")
            .sort_values("Falhas", ascending=False)
            .head(10)
        )

        st.dataframe(
            ips,
            use_container_width=True,
            hide_index=True
        )

    with col2:
        st.subheader("Rotas com mais erros")

        rotas = (
            falhas.groupby("route")
            .size()
            .reset_index(name="Erros")
            .sort_values("Erros", ascending=False)
            .head(10)
        )

        st.dataframe(
            rotas,
            use_container_width=True,
            hide_index=True
        )

    st.divider()

    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Falhas de autenticação ao longo do tempo")

        if not falhas_auth.empty:
            intervalo = obter_intervalo(falhas_auth)

            auth_tempo = falhas_auth.copy()
            auth_tempo["Horário"] = (
                auth_tempo["timestamp"].dt.floor(intervalo)
            )

            auth_tempo = (
                auth_tempo.groupby("Horário")
                .size()
                .reset_index(name="Falhas")
            )

            fig = px.line(
                auth_tempo,
                x="Horário",
                y="Falhas",
                markers=True
            )

            mostrar_grafico(fig)
        else:
            st.info("Nenhuma falha de autenticação encontrada.")

    with col2:
        st.subheader("Ocorrências por país")

        paises = (
            falhas.groupby("country")
            .size()
            .reset_index(name="Ocorrências")
            .sort_values("Ocorrências", ascending=False)
        )

        if not paises.empty:
            fig = px.bar(
                paises,
                x="country",
                y="Ocorrências",
                title="Falhas por país"
            )
            mostrar_grafico(fig)
        else:
            st.info("Não existem falhas registradas.")

# =====================================================
# 04 - RECEITA E RELATÓRIOS
# =====================================================

elif pagina == "04 - Receita e relatórios":

    st.header("04 - Resultados e receita")
    st.write("Indicadores financeiros e possíveis incidentes encontrados.")

    # Filtrar somente compras concluídas
    compras = df[
        df["event"] == "purchase_completed"
    ].copy()

    # Valores financeiros válidos
    compras = compras[
        compras["order_id"].notna()
        & (compras["order_value"] > 0)
    ].copy()

    # Um registro por pedido
    compras = (
        compras.sort_values("timestamp")
        .drop_duplicates(subset=["order_id"], keep="first")
    )

    receita = compras["order_value"].sum()
    quantidade_pedidos = compras["order_id"].nunique()

    ticket_medio = (
        receita / quantidade_pedidos
        if quantidade_pedidos > 0 else 0
    )

    c1, c2, c3 = st.columns(3)

    c1.metric(
        "Receita total",
        formatar_reais(receita)
    )

    c2.metric(
        "Pedidos únicos",
        f"{quantidade_pedidos:,}"
    )

    c3.metric(
        "Ticket médio",
        formatar_reais(ticket_medio)
    )

    st.divider()

    st.subheader("Receita ao longo do tempo")

    if not compras.empty:

        intervalo = obter_intervalo(compras)

        compras["Período"] = (
            compras["timestamp"].dt.floor(intervalo)
        )

        receita_tempo = (
            compras.groupby("Período")["order_value"]
            .sum()
            .reset_index()
        )

        fig = px.line(
            receita_tempo,
            x="Período",
            y="order_value",
            markers=True,
            title="Receita por período",
            labels={
                "order_value": "Receita (R$)",
                "Período": "Data"
            }
        )

        mostrar_grafico(fig)

        st.subheader("Pedidos concluídos")

        st.dataframe(
            compras[
                ["timestamp", "order_id", "order_value", "service"]
            ].rename(columns={
                "timestamp": "Data",
                "order_id": "Pedido",
                "order_value": "Valor (R$)",
                "service": "Serviço"
            }),
            use_container_width=True,
            hide_index=True
        )

    else:
        st.info("Nenhuma compra concluída encontrada no período.")

    st.divider()

    st.subheader("🚨 Relatório de possíveis incidentes")

    incidentes = gerar_incidentes(df)

    if not incidentes.empty:

        incidentes = incidentes.sort_values(
            "Horário",
            ascending=False
        )

        st.dataframe(
            incidentes,
            use_container_width=True,
            hide_index=True
        )

        st.caption(
            "Os incidentes são sugestões automáticas baseadas em "
            "regras simples. Não representam confirmação de ataque "
            "ou indisponibilidade."
        )

    else:
        st.success(
            "Nenhum incidente que atenda aos critérios definidos foi identificado."
        )

# =====================================================
# RODAPÉ
# =====================================================

st.divider()

st.caption(
    "Dashboard de Observabilidade | "
    "Dados sintéticos de e-commerce | "
    "Horários em UTC"
)
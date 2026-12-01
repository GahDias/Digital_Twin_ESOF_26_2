import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS campus (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    contexto TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS objetos (
    id TEXT PRIMARY KEY,
    documento TEXT NOT NULL,
    historico TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS submissoes (
    id TEXT PRIMARY KEY,
    autor TEXT NOT NULL,
    chave TEXT NOT NULL,
    conteudo TEXT NOT NULL,
    recibo TEXT NOT NULL,
    corpo TEXT NOT NULL,
    objeto TEXT NOT NULL,
    estado TEXT NOT NULL,
    UNIQUE (autor, chave)
);
CREATE INDEX IF NOT EXISTS submissoes_estado ON submissoes (estado);
CREATE TABLE IF NOT EXISTS eventos_pendentes (
    id TEXT PRIMARY KEY,
    chave_roteamento TEXT NOT NULL,
    evento TEXT NOT NULL
);
"""


def agora() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


class RepositorioSQLite:
    def __init__(self, caminho: str | Path, modelo: dict):
        self.caminho = Path(caminho)
        self.caminho.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._conectar()) as conexao:
            conexao.executescript(_SCHEMA)
        with self.transacao() as tx:
            if tx.conexao.execute("SELECT 1 FROM campus").fetchone() is None:
                contexto = {chave: valor for chave, valor in modelo.items() if chave != "objetos"}
                tx.conexao.execute("INSERT INTO campus VALUES (1, ?)", (json.dumps(contexto),))
                carregado_em = agora()
                for objeto in modelo["objetos"]:
                    metadados = objeto.get("metadados", {})
                    historico = {
                        "objetoId": objeto["id"],
                        "versoes": [{
                            "versao": metadados.get("versao", 1),
                            "validoDe": metadados.get("atualizadoEm", carregado_em),
                            "alteradoPor": metadados.get("alteradoPor", "carga-inicial"),
                            "motivo": "Carga inicial do Campus Domain",
                            "objeto": objeto,
                        }],
                    }
                    tx.gravar_objeto(objeto, historico)

    def _conectar(self):
        return sqlite3.connect(self.caminho, timeout=15, isolation_level=None)

    @contextmanager
    def transacao(self, *, escrita=True):
        with closing(self._conectar()) as conexao:
            conexao.execute("BEGIN IMMEDIATE" if escrita else "BEGIN")
            with conexao:
                yield Transacao(conexao)


class Transacao:
    def __init__(self, conexao: sqlite3.Connection):
        self.conexao = conexao

    def recibo(self, autor, chave):
        linha = self.conexao.execute(
            "SELECT conteudo, recibo FROM submissoes WHERE autor = ? AND chave = ?", (autor, chave)
        ).fetchone()
        if linha is not None:
            return linha[0], json.loads(linha[1])
        return None

    def nova_submissao(self, corpo, objeto, chave, conteudo):
        dados = json.dumps(corpo)
        self.conexao.execute(
            "INSERT INTO submissoes VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (corpo["id"], corpo["autor"], chave, conteudo, dados, dados, json.dumps(objeto), corpo["estado"]),
        )

    def buscar_submissao(self, identificador):
        linha = self.conexao.execute("SELECT corpo, objeto FROM submissoes WHERE id = ?", (identificador,)).fetchone()
        if linha is not None:
            return json.loads(linha[0]), json.loads(linha[1])
        return None

    def salvar_submissao(self, corpo):
        self.conexao.execute(
            "UPDATE submissoes SET corpo = ?, estado = ? WHERE id = ?",
            (json.dumps(corpo), corpo["estado"], corpo["id"]),
        )

    def listar_pendentes(self, pagina, limite):
        filtro = "FROM submissoes WHERE estado = 'PENDENTE'"
        total = self.conexao.execute("SELECT COUNT(*) " + filtro).fetchone()[0]
        inicio = (pagina - 1) * limite
        itens = []
        if inicio < total:
            linhas = self.conexao.execute(
                "SELECT corpo " + filtro + " ORDER BY rowid LIMIT ? OFFSET ?", (limite, inicio)
            )
            for (dados,) in linhas:
                corpo = json.loads(dados)
                corpo.pop("proposta")
                itens.append(corpo)
        return {"pagina": pagina, "limite": limite, "total": total, "itens": itens}

    def objeto(self, identificador):
        linha = self.conexao.execute("SELECT documento, historico FROM objetos WHERE id = ?", (identificador,)).fetchone()
        if linha is not None:
            return json.loads(linha[0]), json.loads(linha[1])
        return None

    def campus_com(self, objeto):
        (contexto,) = self.conexao.execute("SELECT contexto FROM campus").fetchone()
        linhas = self.conexao.execute("SELECT documento FROM objetos WHERE id <> ? ORDER BY id", (objeto["id"],))
        return {**json.loads(contexto), "objetos": [*(json.loads(dados) for (dados,) in linhas), objeto]}

    def gravar_objeto(self, objeto, historico):
        self.conexao.execute(
            """INSERT INTO objetos VALUES (?, ?, ?)
               ON CONFLICT (id) DO UPDATE SET documento = excluded.documento, historico = excluded.historico""",
            (objeto["id"], json.dumps(objeto), json.dumps(historico)),
        )

    def registrar_evento(self, chave, evento):
        self.conexao.execute("INSERT INTO eventos_pendentes VALUES (?, ?, ?)", (evento["idEvento"], chave, json.dumps(evento)))

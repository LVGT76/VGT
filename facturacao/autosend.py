"""Envio automático à AGT: tarefa de fundo que envia pendentes e consulta resultados, com repetição.

Em falha (sem rede, erro da AGT) espera cada vez mais (intervalo x 2^falhas, no máximo 1 hora) e volta a tentar.
Desligado por omissão: AGT_AUTO_SECONDS=60 liga-o (intervalo base em segundos). Precisa de AGT_BASE_URL.
Os documentos enviados com mais de 24 h de atraso sofrem penalização («P»), por isso a interface avisa
quando há pendentes com mais de 20 h (ver service.compliance).
"""
import threading
from datetime import datetime, timedelta
from typing import Callable, Optional

from sqlalchemy import select

from . import agt_client, db, service

MAX_WAIT = 3600


class AutoSender:
    def __init__(self, engine, cfg, keys, transport_factory: Callable, interval: float):
        self.engine, self.cfg, self.keys, self.factory, self.interval = engine, cfg, keys, transport_factory, interval
        self.state = {}                  # company_id -> {"failures", "next_try", "last_error", "last_ok"}
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

    # --- um ciclo (também usado nos testes) ---
    def run_once(self, now: Optional[datetime] = None) -> dict:
        now = now or service.now_tz()
        out = {}
        try:
            transport = self.factory()
        except agt_client.AgtError as e:
            return {"error": str(e)}
        with self.engine.begin() as c:
            company_ids = list(c.execute(select(db.companies.c.id)).scalars())
        for cid in company_ids:
            st = self.state.setdefault(cid, {"failures": 0, "next_try": None, "last_error": None, "last_ok": None})
            if st["next_try"] and now < st["next_try"]:
                out[cid] = "à espera"
                continue
            try:
                with self.engine.begin() as c:
                    sub = agt_client.submit_pending(c, self.cfg, self.keys, cid, transport, now)
                    ref = agt_client.refresh_status(c, self.cfg, self.keys, cid, transport, now)
                if sub["errors"]:
                    raise agt_client.AgtError(str(sub["errors"][0])[:200])
                st.update(failures=0, next_try=None, last_error=None, last_ok=now.isoformat(timespec="seconds"))
                out[cid] = {"submitted": sub["sent"], "updated": ref["updated"]}
            except Exception as e:       # noqa: BLE001 - a tarefa de fundo nunca pode morrer
                st["failures"] += 1
                wait = min(self.interval * (2 ** st["failures"]), MAX_WAIT)
                st.update(last_error=str(e)[:200], next_try=now + timedelta(seconds=wait))
                out[cid] = f"erro (nova tentativa em {int(wait)}s)"
        return out

    def start(self):
        def loop():
            while not self._stop.wait(self.interval):
                try:
                    self.run_once()
                except Exception:        # noqa: BLE001
                    pass
        self._thread = threading.Thread(target=loop, daemon=True, name="agt-autosend")
        self._thread.start()

    def stop(self):
        self._stop.set()

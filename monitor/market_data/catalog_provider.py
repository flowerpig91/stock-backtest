"""Public ETF metadata providers used only when the local catalog misses."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class EtfMetadata:
    code: str
    name: str
    provider: str
    market: str = "A股"
    region: str = "cn"
    type: str = "ETF"
    index_name: str = ""
    currency: str = "CNY"
    is_qdii: bool = False


class EtfCatalogProvider(Protocol):
    name: str

    def fetch_etf(self, code: str) -> EtfMetadata | None: ...


def normalize_cn_etf_code(code: str) -> str | None:
    """Only accept ETF families traded on the Shanghai/Shenzhen exchanges."""
    value = str(code or "").strip()
    if len(value) != 6 or not value.isdigit():
        return None
    if value.startswith("159") or value.startswith(("51", "56", "58")):
        return value
    return None


def _provider_symbol(code: str) -> str:
    return ("sh." if code.startswith("5") else "sz.") + code


def _classify(code: str, name: str, provider: str) -> EtfMetadata:
    overseas_words = (
        "QDII", "纳指", "纳斯达克", "标普", "日经", "恒生", "中概",
        "德国", "法国", "沙特", "东南亚", "海外", "全球", "美国",
    )
    qdii = any(word.lower() in name.lower() for word in overseas_words)
    return EtfMetadata(
        code=code, name=name.strip() or code, provider=provider,
        market="QDII" if qdii else "A股",
        region="overseas" if qdii else "cn", is_qdii=qdii,
    )


class BaoStockEtfCatalogProvider:
    name = "baostock"

    def fetch_etf(self, code: str) -> EtfMetadata | None:
        code = normalize_cn_etf_code(code)
        if code is None:
            return None
        import baostock as bs

        login = bs.login()
        if login.error_code != "0":
            raise RuntimeError(f"BaoStock登录失败：{login.error_msg}")
        try:
            result = bs.query_stock_basic(code=_provider_symbol(code))
            if result.error_code != "0":
                raise RuntimeError(f"BaoStock基础资料查询失败：{result.error_msg}")
            while result.next():
                row = dict(zip(result.fields, result.get_row_data()))
                if row.get("code", "").lower() != _provider_symbol(code):
                    continue
                name = str(row.get("code_name") or "").strip()
                status = str(row.get("status") or "1").strip()
                if name and status != "0":
                    return _classify(code, name, self.name)
        finally:
            bs.logout()
        return None


class AkShareEtfCatalogProvider:
    name = "akshare"

    def fetch_etf(self, code: str) -> EtfMetadata | None:
        code = normalize_cn_etf_code(code)
        if code is None:
            return None
        import akshare as ak

        frame = ak.fund_etf_spot_em()
        if frame is None or frame.empty:
            return None
        code_column = next((c for c in ("代码", "基金代码") if c in frame.columns), None)
        name_column = next((c for c in ("名称", "基金简称") if c in frame.columns), None)
        if not code_column or not name_column:
            return None
        matched = frame[frame[code_column].astype(str).str.zfill(6) == code]
        if matched.empty:
            return None
        return _classify(code, str(matched.iloc[0][name_column]), self.name)


class EtfCatalogFetchGateway:
    def __init__(self, providers: list[EtfCatalogProvider]):
        self.providers = providers

    def fetch_etf(self, code: str) -> EtfMetadata | None:
        if normalize_cn_etf_code(code) is None:
            return None
        for provider in self.providers:
            try:
                result = provider.fetch_etf(code)
            except Exception:
                continue
            if result is not None:
                return result
        return None


def create_etf_catalog_fetch_gateway() -> EtfCatalogFetchGateway:
    # BaoStock is deliberately first; changing this route does not affect services.
    return EtfCatalogFetchGateway([
        BaoStockEtfCatalogProvider(), AkShareEtfCatalogProvider(),
    ])

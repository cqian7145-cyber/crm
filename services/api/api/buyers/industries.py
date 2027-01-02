"""Versioned research profiles. Never infer a buyer role from the selected target."""

from pydantic import BaseModel, Field, model_validator

from .store import digest, require


class Profile(BaseModel):
    name: str
    terms: list[str] = Field(min_length=1)
    aliases: list[str]
    buyers: dict[str, str]
    exclude: list[str]
    review: list[str]
    weights: dict[str, int]

    @model_validator(mode="after")
    def validate_rules(self):
        if (
            set(self.weights) != {"品类", "角色", "交付", "规模", "规格与起订量"}
            or sum(self.weights.values()) != 100
            or min(self.weights.values()) < 0
        ):
            raise ValueError("Invalid weights")
        if (
            not self.buyers.keys()
            <= {"distributor", "store", "importer", "school", "hq"}
            or not self.buyers
        ):
            raise ValueError("Unknown channel")
        return self


def profile(name, terms, aliases, buyers, exclude, review, weights):
    values = Profile(
        name=name,
        terms=terms,
        aliases=aliases,
        buyers=buyers,
        exclude=exclude,
        review=review,
        weights=dict(
            zip(["品类", "角色", "交付", "规模", "规格与起订量"], weights, strict=True)
        ),
    ).model_dump()
    return dict(values, version=digest(values)[:12])


PROFILES = {
    "craft": profile(
        "特色文创",
        ["embroidered pouch", "batik bag", "artisan gifts"],
        ["苗绣", "蜡染", "文创", "刺绣包", "刺绣收纳包", "手工艺品"],
        {
            "distributor": "corporate gifts",
            "store": "museum shop",
            "importer": "handicraft importer",
            "hq": "gift retail chain",
        },
        ["embroidery machine", "sewing class"],
        ["纹样使用授权", "礼品定制", "包装与批次一致性"],
        [35, 25, 15, 10, 15],
    ),
    "wood": profile(
        "木雕工艺品",
        ["wooden gifts", "wood carving", "wooden desk organizer"],
        ["木雕", "木制礼品", "木质礼品", "木质摆件", "木质工艺品"],
        {
            "distributor": "gift wholesaler",
            "store": "home decor retailer",
            "importer": "home decor importer",
        },
        ["woodworking machinery", "timber mill"],
        ["木材种类与来源", "雕刻精度", "防潮与包装"],
        [35, 25, 10, 10, 20],
    ),
    "toy": profile(
        "木质玩具",
        ["wooden toys", "wooden puzzle", "wooden model kit"],
        [
            "木制玩具",
            "木质玩具",
            "木质拼图",
            "木制拼图",
            "木雕玩具",
            "木质雕刻工艺玩具",
            "积木",
            "拼装模型",
            "益智玩具",
        ],
        {
            "distributor": "toy distributor",
            "store": "hobby shop",
            "importer": "toy importer",
            "school": "education supplier",
        },
        ["pet toys", "dog toy"],
        ["目标年龄与实际用途", "涂层材料", "目标市场检测文件"],
        [30, 25, 15, 5, 25],
    ),
    "home": profile(
        "轻工日用品",
        ["homeware", "storage organizer", "household goods"],
        ["日用品", "收纳用品", "家居用品", "办公用品", "轻工"],
        {
            "importer": "homeware importer",
            "distributor": "household wholesaler",
            "store": "homeware retailer",
            "hq": "retail chain",
        },
        ["cleaning services", "self storage"],
        ["价格带", "起订量", "包装体积与交付"],
        [25, 25, 15, 15, 20],
    ),
    "industrial": profile(
        "工业品",
        ["industrial supplies", "precision parts", "hardware"],
        ["五金", "机械零件", "工业品", "工业耗材", "机械配件"],
        {
            "distributor": "MRO distributor",
            "importer": "hardware importer",
            "hq": "equipment manufacturer",
        },
        ["software services", "recruitment agency"],
        ["具体型号", "公差和材料要求", "适配标准与售后"],
        [25, 20, 10, 10, 35],
    ),
}


def rules(key):
    require(key in PROFILES, "不支持的行业模板", 422)
    return PROFILES[key]


def detect(text):
    ranked = [
        (len(t), k)
        for k, p in PROFILES.items()
        for t in p["terms"] + p["aliases"]
        if t.casefold() in text.casefold()
    ]
    return max(ranked, default=(0, ""))[1]


def suggest_terms(text, profile):
    """Prefer a specific observed phrase to unrelated alternatives within a vertical."""
    terms = profile.get("terms", [])
    if not terms:
        return []
    cues = {
        "embroidered pouch": ("苗绣", "刺绣包", "刺绣收纳包"),
        "batik bag": ("蜡染",),
        "artisan gifts": ("手工艺品", "文创"),
        "wood carving": ("木雕",),
        "wooden puzzle": ("拼图",),
        "wooden model kit": ("拼装模型",),
        "storage organizer": ("收纳用品",),
        "precision parts": ("机械零件", "机械配件"),
        "hardware": ("五金",),
    }
    folded = text.casefold()
    hits = [
        (len(cue), term)
        for term in terms
        for cue in (term, *cues.get(term, ()))
        if cue in folded
    ]
    if not hits:
        return terms[:1]
    return [max(hits)[1]]

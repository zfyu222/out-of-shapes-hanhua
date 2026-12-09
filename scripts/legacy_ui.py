"""Localize the in-use Pixel Crushers legacy dialogue and quest screens."""

SUBTITLE_SIZE = 30
SUBTITLE_HEIGHT = 200
RESPONSE_SIZE = 29
RESPONSE_HEIGHT = 90
RESPONSE_PANEL_HEIGHT = 574
PORTRAIT_HEIGHT = 34
MENU_REFERENCE = {"x": 1280.0, "y": 720.0}

# Each row is ordered as abandon, cancel, confirmation, quest title,
# active, completed, window title, and close in that scene's quest window.
QUEST_CONTROLS = {
    "level0": (984, 983, 982, 987, 979, 973, 975, 985),
    "level2": (21352, 21351, 21354, 21355, 21363, 21361, 21359, 21357),
    "level7": (1139, 1138, 1141, 1134, 1142, 1148, 1146, 1136),
    "level9": (1102, 1103, 1104, 1107, 1115, 1113, 1111, 1109),
    "level17": (2290, 2289, 2288, 2293, 2285, 2279, 2281, 2291),
    "level18": (994, 993, 996, 989, 997, 1003, 1001, 991),
    "level19": (20030, 20029, 20028, 20033, 20041, 20035, 20037, 20031),
    "level20": (21251, 21250, 21253, 21254, 21262, 21260, 21258, 21256),
}
# The existing uGUI quest prefab has already been translated and reviewed.
QUEST_STRINGS = (
    ("Abandon", "Abandon", 422, "ClickConfirmAbandonQuest"),
    ("Cancel", "Cancel", 346, "ClickCancelAbandonQuest"),
    ("Abandon this quest?", "Abandon Quest?", 350, None),
    ("Quest Title", "Quest Title", 360, None),
    ("Active", "Active", 342, "ClickShowActiveQuests"),
    ("Completed", "Completed", 369, "ClickShowCompletedQuests"),
    ("Quest Log", "Quest Journal", 366, None),
    ("Close", "Close", 363, "ClickClose"),
)
QUEST_POPUPS = {
    "level0": 981, "level2": 21353, "level7": 1140, "level9": 1105,
    "level17": 2287, "level18": 995, "level19": 20027, "level20": 21252,
}
MENU_SCALERS = {
    "level1": 2843, "level2": 21661, "level5": 3455, "level7": 1003,
    "level8": 9873, "level9": 853, "level10": 11213, "level11": 1558,
    "level12": 16688, "level13": 2672, "level14": 7054, "level15": 1741,
    "level16": 10214, "level17": 2325, "level18": 975, "level19": 20353,
    "level20": 21549, "sharedassets0.assets": 1007,
}


def style_map(skin):
    return {style["m_Name"]: style for style in skin["m_CustomStyles"]}


def set_size(style, before, after):
    if style["m_FontSize"] != before:
        raise ValueError(f"Unexpected font size for {style['m_Name']}")
    style["m_FontSize"] = after


def patch_dialogue(asset, serialized_tree):
    ids = (715, 718, 727, 733, 1046, 1049, 728, 729, 730, 731)
    trees = {id_: serialized_tree(asset.objects[id_]) for id_ in ids}
    styles = style_map(trees[715])
    if not styles["Subtitle"]["m_WordWrap"]:
        raise ValueError("Dialogue subtitles must support wrapping")
    set_size(styles["Subtitle"], 22, SUBTITLE_SIZE)
    set_size(styles["ResponseButton"], 22, RESPONSE_SIZE)
    response = styles["ResponseButton"]
    response["m_WordWrap"] = True
    response["m_Padding"]["m_Top"] = response["m_Padding"]["m_Bottom"] = 2
    subtitle_rect = trees[727]["scaledRect"]
    if (trees[727]["guiStyleName"] != "Subtitle"
            or subtitle_rect["height"] != {"scale": 0, "value": 116.0}):
        raise ValueError("Unexpected original subtitle label")
    subtitle_rect["height"]["value"] = subtitle_rect["minPixelHeight"] = SUBTITLE_HEIGHT
    # Keep the bottom-aligned subtitle panel inside its former footprint when
    # the common parent grows to accommodate six two-line response buttons.
    dialogue_rect = trees[733]["scaledRect"]
    if dialogue_rect["height"]["value"] != 260.0:
        raise ValueError("Unexpected original dialogue panel height")
    trees[718]["scaledRect"]["height"] = {"scale": 0, "value": 260.0}
    dialogue_rect["height"]["value"] = RESPONSE_PANEL_HEIGHT
    for index, id_ in enumerate(ids[4:]):
        button = trees[id_]
        rect = button["scaledRect"]
        if (button["guiStyleName"] != "ResponseButton"
                or rect["height"]["value"] != 36.0 or rect["y"]["value"] != -22 - 36 * index):
            raise ValueError(f"Unexpected response button layout: {id_}")
        rect["height"]["value"] = RESPONSE_HEIGHT
        rect["y"]["value"] = -14 - RESPONSE_HEIGHT * index
    for id_, tree in trees.items():
        asset.objects[id_].save_typetree(tree)
    return set(ids)


def patch_quest_skin(asset, serialized_tree):
    obj = asset.objects[716]
    skin = serialized_tree(obj)
    styles = style_map(skin)
    if not {"Window Title", "Alternate Button"}.issubset(styles):
        raise ValueError("Unexpected legacy quest skin")
    for style, old, size in (
        (skin["m_label"], 0, 28),
        (skin["m_button"], 22, 29),
        (styles["Window Title"], 24, 29),
        (styles["Alternate Button"], 24, 28),
    ):
        set_size(style, old, size)
        style["m_Padding"]["m_Top"] = style["m_Padding"]["m_Bottom"] = 3
    skin["m_label"]["m_WordWrap"] = True
    obj.save_typetree(skin)


def quest_labels(resolver):
    labels = []
    for source, reviewed, id_, message in QUEST_STRINGS:
        ordinal = resolver.mapping[f"sharedassets1.assets#{id_}/m_Text"]
        if resolver.sources[ordinal] != reviewed:
            raise ValueError(f"Previously reviewed quest label changed: {id_}")
        labels.append((source, resolver.targets[ordinal], message))
    return labels


def patch_quest_controls(asset, labels, serialized_tree):
    ids = QUEST_CONTROLS[asset.name]
    for id_, (source, translated, message) in zip(ids, labels, strict=True):
        obj = asset.objects[id_]
        tree = serialized_tree(obj)
        if tree["text"] != source or tree.get("message") != message:
            raise ValueError(f"Quest text or event changed: {asset.name}#{id_}")
        tree["text"] = translated
        obj.save_typetree(tree)
    return set(ids)


def patch_legacy_followup(asset, labels, serialized_tree):
    changed = set()
    if asset.name in MENU_SCALERS:
        obj = asset.objects[MENU_SCALERS[asset.name]]
        tree = serialized_tree(obj)
        if (tree["m_UiScaleMode"] != 0 or tree["m_ScaleFactor"] != 1.0
                or tree["m_ReferenceResolution"] != {"x": 800.0, "y": 600.0}):
            raise ValueError(f"Unexpected menu scale settings: {asset.name}")
        tree["m_UiScaleMode"] = 1  # ScaleWithScreenSize
        tree["m_ScreenMatchMode"] = 1  # Expand: preserve the reference area on both axes.
        tree["m_ReferenceResolution"] = MENU_REFERENCE.copy()
        obj.save_typetree(tree)
        changed.add(obj.path_id)
    if asset.name == "sharedassets0.assets":
        skin, quest_skin, label = (asset.objects[id_] for id_ in (715, 716, 719))
        skin_tree, quest_tree, label_tree = map(serialized_tree, (skin, quest_skin, label))
        set_size(style_map(skin_tree)["PortraitName"], 20, 26)
        set_size(quest_tree["m_window"], 0, 24)
        rect = label_tree["scaledRect"]
        if label_tree["guiStyleName"] != "PortraitName" or rect["height"]["value"] != 22.0:
            raise ValueError("Unexpected speaker-name layout")
        rect["height"]["value"] = rect["minPixelHeight"] = PORTRAIT_HEIGHT
        for obj, tree in ((skin, skin_tree), (quest_skin, quest_tree), (label, label_tree)):
            obj.save_typetree(tree)
            changed.add(obj.path_id)
    if asset.name in QUEST_POPUPS:
        popup = asset.objects[QUEST_POPUPS[asset.name]]
        tree = serialized_tree(popup)
        caption = labels[2][1]
        if tree["text"] != "Abandon Quest" or not caption.endswith("？"):
            raise ValueError(f"Unexpected abandon-quest title: {asset.name}")
        tree["text"] = caption.removesuffix("？")
        tree["scaledRect"]["height"]["value"] = 180.0
        popup.save_typetree(tree)
        changed.add(popup.path_id)
        for id_, key, original, replacement in zip(
            QUEST_CONTROLS[asset.name][:4], ("height", "height", "y", "y"),
            (30.0, 30.0, 30.0, 60.0), (50.0, 50.0, 38.0, 80.0), strict=True
        ):
            obj = asset.objects[id_]
            tree = serialized_tree(obj)
            size = tree["scaledRect"][key]
            if size != {"scale": 0, "value": original}:
                raise ValueError(f"Unexpected abandon-quest control geometry: {asset.name}#{id_}")
            size["value"] = replacement
            obj.save_typetree(tree)
            changed.add(id_)
    return changed

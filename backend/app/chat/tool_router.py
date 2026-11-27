from __future__ import annotations

import re

from app.chat.tool_registry import ResolvedTool

TOOL_DOMAINS = {
    "get_lists": "lists", "create_list": "lists", "update_list": "lists", "delete_list": "lists",
    "create_list_item": "lists", "update_list_item": "lists", "delete_list_item": "lists",
    "add_recipe_to_list": "lists", "remove_recipe_from_list": "lists", "add_people_to_list": "lists",
    "get_events": "events", "create_event": "events", "update_event": "events", "delete_event": "events",
    "add_lists_to_event": "events", "remove_lists_from_event": "events",
    "search_recipes": "recipes", "get_saved_recipes": "saved", "save_recipe": "saved",
    "remove_saved_recipe": "saved",
}
DOMAIN_WORDS = {
    "lists": r"\b(lists?|listas?|compras?|itens?|mercado|shopping lists?|grocer(?:y|ies)|items?)\b",
    "recipes": r"\b(receitas?|recipes?|ingredientes?|ingredients?|food|comida|jantar|almo[cç]o|sobremesas?|café da manhã|dinner|desserts?|breakfast|lunch|snack|sugest\w*|recommend\w*)\b",
    "saved": r"\b(favorit\w*|salv\w*|guardad\w*|save|saved|favorites?|bookmarks?)\b",
    "events": r"\b(eventos?|calend[aá]rio|agenda|events?|calendar|schedule)\b",
}
ACTION_WORDS = {
    "read": r"\b(consult\w*|mostr\w*|listar\w*|ver|busc\w*|pesquis\w*|encontr\w*|procure\w*|show|view|find|search|get|recomend\w*|suggest\w*)\b",
    "create": r"\b(cri\w*|adicion\w*|inclu\w*|colo(?:c|qu)\w*|p[oõ]e|save|salve|salvar|guarde|guardar|create|add|make)\b",
    "update": r"\b(atualiz\w*|editar|edite|mudar|mude|alterar|altere|renome\w*|rename|marcar|desmarcar|associ\w*|vincul\w*|link|check(?:ed)?|update|edit|change|mark)\b",
    "delete": r"\b(exclu\w*|apag\w*|remov\w*|delet\w*|delete|remove|clear)\b",
    "share": r"\b(compartilh\w*|convid\w*|share|invite|collaborator|colaborador)\b",
}
PRONOUNS = re.compile(r"\b(it|this|that|there|her|him|ela|ele|isso|essa|esse|nela|nele|dela|dele)\b", re.I)
SIMPLE = re.compile(r"^(hi|hello|hey|thanks|thank you|oi|olá|ola|obrigad[oa]s?|bom dia|boa tarde|boa noite)[.!? ]*$", re.I)


def select_tools(message: str, tools: list[ResolvedTool], *, last_domain: str | None = None, last_entity_type: str | None = None) -> list[ResolvedTool]:
    if SIMPLE.fullmatch(message.strip()):
        return []
    names: set[str] = set()
    previous_domain = last_domain
    for clause in re.split(r"\s+(?:e|and|then|depois|also|também)\s+|[,;]", message.casefold()):
        domains = {domain for domain, pattern in DOMAIN_WORDS.items() if re.search(pattern, clause)}
        actions = {action for action, pattern in ACTION_WORDS.items() if re.search(pattern, clause)}
        if previous_domain == "events" and "lists" in domains and "update" in actions:
            domains.add("events")
        if not domains and previous_domain and (actions or PRONOUNS.search(clause)):
            domains.add(previous_domain)
        if PRONOUNS.search(clause) and previous_domain:
            domains.add(previous_domain)
        if not domains:
            continue
        previous_domain = next(iter(domains)) if len(domains) == 1 else previous_domain
        if not actions:
            actions = {"read"}

        recipe_mention = bool(re.search(DOMAIN_WORDS["recipes"], clause))
        list_mention = bool(re.search(DOMAIN_WORDS["lists"], clause))
        item_mention = bool(re.search(r"\b(itens?|items?|arroz|feij[aã]o|leite|milk|produto|products?)\b", clause))
        delete_item_syntax = bool(re.search(r"\b(exclu\w*|apag\w*|remov\w*|delet\w*|delete|remove)\b.+\b(da|do|from)\s+(?:minha\s+|the\s+)?lista\b", clause))
        clause_tools: set[str] = set()

        if "saved" in domains:
            if "delete" in actions:
                clause_tools.add("remove_saved_recipe")
            elif "create" in actions or "update" in actions:
                clause_tools.add("save_recipe")
            else:
                clause_tools.add("get_saved_recipes")
        if "recipes" in domains and "saved" not in domains:
            if list_mention and ("create" in actions or "update" in actions):
                clause_tools.add("add_recipe_to_list")
            else:
                clause_tools.add("search_recipes")
        if "lists" in domains:
            if "events" in domains and "update" in actions:
                clause_tools.add("add_lists_to_event")
            elif "share" in actions or re.search(r"@|\b(amigos?|friends?|colaboradores?)\b", clause):
                clause_tools.add("add_people_to_list")
            elif "delete" in actions:
                clause_tools.add("delete_list_item" if item_mention or delete_item_syntax or (PRONOUNS.search(clause) and last_entity_type == "item") else "delete_list")
            elif "update" in actions:
                clause_tools.add("update_list_item" if item_mention else "update_list")
            elif "create" in actions:
                if recipe_mention:
                    clause_tools.add("add_recipe_to_list")
                elif item_mention or re.search(r"\b(na|n[ao]|to|into)\s+(?:minha|minha|the\s+)?(?:lista|list)\b|\b(?:nela|nesta|nessa)\b", clause) or (PRONOUNS.search(clause) and last_entity_type in {"list", "lists"}):
                    clause_tools.add("create_list_item")
                else:
                    clause_tools.add("create_list")
            else:
                clause_tools.add("get_lists")
        if "events" in domains:
            if list_mention and actions & {"create", "update"}:
                clause_tools.add("add_lists_to_event")
            elif "delete" in actions:
                clause_tools.add("delete_event")
            elif "update" in actions:
                clause_tools.add("update_event")
            elif "create" in actions:
                clause_tools.add("create_event")
            else:
                clause_tools.add("get_events")
        names.update(clause_tools)

    if last_domain == "lists" and last_entity_type == "item" and PRONOUNS.search(message):
        names &= {"get_lists", "update_list_item", "delete_list_item", "create_list_item"}
    elif last_domain == "lists" and last_entity_type in {"list", "lists"} and PRONOUNS.search(message):
        names &= {"get_lists", "create_list_item", "update_list", "delete_list", "add_recipe_to_list", "remove_recipe_from_list", "add_people_to_list"}
    return [tool for tool in tools if tool.name in names]


def infer_domain(tool_name: str) -> str | None:
    return TOOL_DOMAINS.get(tool_name)


def has_action_intent(message: str) -> bool:
    return any(re.search(pattern, message.casefold()) for action, pattern in ACTION_WORDS.items() if action != "read")

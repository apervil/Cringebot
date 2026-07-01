import os
import json
import math
import random
import requests
import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("DISCORD_TOKEN")
DATA_FILE = "data/anime_list.json"
ANILIST_URL = "https://graphql.anilist.co"
STATUS_OPTIONS = ["pendiente", "viendo", "completado", "pausado", "abandonado"]

intents = discord.Intents.default()
bot = commands.Bot(command_prefix="!", intents=intents)


def ensure_data_file():
    os.makedirs("data", exist_ok=True)
    if not os.path.exists(DATA_FILE):
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump([], f, ensure_ascii=False, indent=2)


def save_list(data):
    ensure_data_file()
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_list():
    ensure_data_file()
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            content = f.read().strip()
            data = json.loads(content) if content else []
    except (FileNotFoundError, json.JSONDecodeError):
        data = []

    changed = False
    for item in data:
        if "anilist_id" not in item:
            item["anilist_id"] = None
            changed = True
        if "title" not in item:
            item["title"] = "Sin título"
            changed = True
        if "status" not in item:
            item["status"] = "pendiente"
            changed = True
        if "added_by" not in item:
            item["added_by"] = None
            changed = True
        if "added_by_name" not in item:
            item["added_by_name"] = "Desconocido"
            changed = True
        if "ratings" not in item:
            item["ratings"] = []
            changed = True

    if changed:
        save_list(data)
    return data


def normalize_status(s):
    return (s or "").strip().lower()


def title_of(anime):
    t = anime.get("title", {})
    return t.get("romaji") or t.get("english") or t.get("native") or "Sin título"


def format_date(d):
    if not d or d.get("year") is None:
        return "N/A"
    y = d.get("year")
    m = d.get("month") or 1
    day = d.get("day") or 1
    return f"{y:04d}-{m:02d}-{day:02d}"


def short_join(values, limit=5):
    values = [v for v in values if v]
    if not values:
        return "N/A"
    return ", ".join(values[:limit])


def get_studio_names(anime):
    studios = anime.get("studios", {}).get("nodes", []) or []
    names = [s.get("name") for s in studios if s.get("name")]
    return names or ["N/A"]


def anime_details_text(anime):
    genres = short_join(anime.get("genres", []), 6)
    studios = short_join(get_studio_names(anime), 3)
    tags = short_join([t["name"] for t in anime.get("tags", []) if t.get("name") and not t.get("isMediaSpoiler")], 5)
    rels = anime.get("relations", {}).get("edges", []) or []
    relations = short_join([f"{e.get('relationType')}: {title_of(e.get('node') or {})}" for e in rels if e.get("node")], 4)

    lines = [
        f"**Score medio:** {anime.get('averageScore') or 'N/A'}",
        f"**Popularidad:** {anime.get('popularity') or 'N/A'}",
        f"**Favoritos:** {anime.get('favourites') or 'N/A'}",
        f"**Episodios:** {anime.get('episodes') or 'N/A'}",
        f"**Formato:** {anime.get('format') or 'N/A'}",
        f"**Estado AniList:** {anime.get('status') or 'N/A'}",
        f"**Temporada:** {anime.get('season') or 'N/A'} {anime.get('seasonYear') or ''}".strip(),
        f"**Origen:** {anime.get('source') or 'N/A'}",
        f"**Duración:** {anime.get('duration') or 'N/A'} min",
        f"**Estreno:** {format_date(anime.get('startDate'))}",
        f"**Final:** {format_date(anime.get('endDate'))}",
        f"**Estudios:** {studios}",
        f"**Géneros:** {genres}",
        f"**Tags:** {tags}",
        f"**Relaciones:** {relations}",
    ]
    return "\n".join(lines)[:1024]


def search_anime(query_text):
    query = """
    query ($search: String) {
      Page(perPage: 10) {
        media(search: $search, type: ANIME) {
          id
          title { romaji english native }
          coverImage { large extraLarge }
          bannerImage
          averageScore
          popularity
          favourites
          episodes
          format
          status
          season
          seasonYear
          source
          duration
          studios { nodes { name } }
          genres
          tags { name rank isMediaSpoiler }
          startDate { year month day }
          endDate { year month day }
          siteUrl
          relations {
            edges {
              relationType
              node {
                id
                title { romaji english native }
                siteUrl
              }
            }
          }
        }
      }
    }
    """
    r = requests.post(ANILIST_URL, json={"query": query, "variables": {"search": query_text}}, timeout=20)
    r.raise_for_status()
    return r.json()["data"]["Page"]["media"]


def fetch_anime_by_title(title):
    try:
        results = search_anime(title)
        return results[0] if results else None
    except Exception:
        return None


def build_anime_embed(anime, entry=None):
    embed = discord.Embed(
        title=title_of(anime),
        url=anime.get("siteUrl"),
        color=discord.Color.purple(),
        description="Ficha del anime"
    )
    cover = anime.get("coverImage", {}).get("extraLarge") or anime.get("coverImage", {}).get("large")
    if cover:
        embed.set_thumbnail(url=cover)
    banner = anime.get("bannerImage")
    if banner:
        embed.set_image(url=banner)
    embed.add_field(name="Datos AniList", value=anime_details_text(anime), inline=False)

    if entry:
        owner = entry.get("added_by_name") or "Desconocido"
        owner_id = entry.get("added_by")
        owner_text = f"<@{owner_id}>" if owner_id else owner
        embed.add_field(name="Añadido por", value=owner_text, inline=True)
        embed.add_field(name="Estado guardado", value=entry.get("status") or "pendiente", inline=True)
        ratings = entry.get("ratings", [])
        if ratings:
            avg = round(sum(r["rating"] for r in ratings) / len(ratings), 1)
            embed.add_field(name="Media usuarios", value=f"{avg}/10 ({len(ratings)} votos)", inline=True)
        else:
            embed.add_field(name="Media usuarios", value="Sin votos", inline=True)
    return embed


def find_saved_anime(data, name):
    name = name.lower().strip()
    for anime in data:
        if anime.get("title", "").lower() == name:
            return anime
    for anime in data:
        if name in anime.get("title", "").lower():
            return anime
    return None


def get_saved_series_options():
    data = load_list()
    opts = []
    seen = set()
    for item in data:
        label = item.get("title", "")
        if label not in seen:
            seen.add(label)
            opts.append((label[:100], label[:100]))
    return opts


def set_user_rating(entry, user_id, user_name, rating, comment):
    ratings = entry.setdefault("ratings", [])
    for r in ratings:
        if r.get("user_id") == user_id:
            r["user_name"] = user_name
            r["rating"] = rating
            r["comment"] = comment
            return
    ratings.append({"user_id": user_id, "user_name": user_name, "rating": rating, "comment": comment})


class RatingModal(discord.ui.Modal, title="Puntuar anime"):
    def __init__(self, series_title: str):
        super().__init__()
        self.series_title = series_title
        self.rating = discord.ui.TextInput(label="Tu nota 1-10", placeholder="Ej: 8", min_length=1, max_length=2)
        self.comment = discord.ui.TextInput(label="Comentario", style=discord.TextStyle.paragraph, required=False, max_length=500)
        self.add_item(self.rating)
        self.add_item(self.comment)

    async def on_submit(self, interaction: discord.Interaction):
        data = load_list()
        entry = find_saved_anime(data, self.series_title)
        if not entry:
            await interaction.response.send_message("No encontré esa serie en tu lista.", ephemeral=True)
            return
        try:
            rating_val = int(str(self.rating.value).strip())
            if rating_val < 1 or rating_val > 10:
                raise ValueError
        except ValueError:
            await interaction.response.send_message("La nota debe ser del 1 al 10.", ephemeral=True)
            return
        set_user_rating(entry, interaction.user.id, interaction.user.display_name, rating_val, str(self.comment.value).strip())
        save_list(data)
        await interaction.response.send_message(f"Tu puntuación para **{self.series_title}** ha sido guardada.", ephemeral=True)


class AnimeDetailsView(discord.ui.View):
    def __init__(self, series_title: str):
        super().__init__(timeout=120)
        self.series_title = series_title

    @discord.ui.button(label="Ver notas", style=discord.ButtonStyle.secondary)
    async def view_notes(self, interaction: discord.Interaction, button: discord.ui.Button):
        data = load_list()
        entry = find_saved_anime(data, self.series_title)
        if not entry:
            await interaction.response.send_message("No encontré esa serie.", ephemeral=True)
            return

        ratings = entry.get("ratings", [])
        if not ratings:
            await interaction.response.send_message("Todavía nadie ha puntuado esta serie.", ephemeral=True)
            return

        embeds = []
        for i, r in enumerate(ratings[:10], start=1):
            user = interaction.guild.get_member(r["user_id"]) if interaction.guild else None
            avatar = None
            if user:
                avatar = str(user.display_avatar.url)
            title = f"{i}. {r['user_name']}"
            desc = f"**Nota:** {r['rating']}/10\n**Comentario:** {r.get('comment') or 'Sin comentario'}"
            e = discord.Embed(title=title, description=desc, color=discord.Color.blurple())
            if avatar:
                e.set_author(name=r["user_name"], icon_url=avatar)
            else:
                e.set_author(name=r["user_name"])
            embeds.append(e)

        await interaction.response.send_message(embeds=embeds, ephemeral=True)

    @discord.ui.button(label="Puntuar / comentar", style=discord.ButtonStyle.primary)
    async def rate(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(RatingModal(self.series_title))


class AnimeNameButton(discord.ui.Button):
    def __init__(self, entry, row):
        super().__init__(
            label=entry["title"][:80],
            style=discord.ButtonStyle.secondary,
            row=row
        )
        self.entry = entry

    async def callback(self, interaction: discord.Interaction):
        anime = fetch_anime_by_title(self.entry["title"])
        if not anime:
            await interaction.response.send_message("No pude cargar la ficha de AniList.", ephemeral=True)
            return
        embed = build_anime_embed(anime, entry=self.entry)
        await interaction.response.send_message(embed=embed, view=AnimeDetailsView(self.entry["title"]), ephemeral=True)


class AnimePageView(discord.ui.View):
    def __init__(self, data, page=0):
        super().__init__(timeout=120)
        self.data = data
        self.page = page
        self.per_page = 5
        self.max_page = max(1, math.ceil(len(self.data) / self.per_page))
        self.rebuild()

    def page_slice(self):
        start = self.page * self.per_page
        end = min(start + self.per_page, len(self.data))
        return self.data[start:end]

    def rebuild(self):
        self.clear_items()

        items = self.page_slice()
        for i, entry in enumerate(items):
            self.add_item(AnimeNameButton(entry, row=i))

        self.prev_btn.row = 4
        self.page_btn.row = 4
        self.next_btn.row = 4

        self.prev_btn.disabled = self.page <= 0
        self.next_btn.disabled = self.page >= self.max_page - 1
        self.page_btn.label = f"Página {self.page + 1}/{self.max_page}"

        self.add_item(self.prev_btn)
        self.add_item(self.page_btn)
        self.add_item(self.next_btn)

    def build_embeds(self):
        embeds = []
        for idx, entry in enumerate(self.page_slice(), start=self.page * self.per_page + 1):
            anime = fetch_anime_by_title(entry["title"])
            embed = discord.Embed(
                title=f"{idx}. {entry['title']}",
                color=discord.Color.blurple(),
                description=(
                    f"**Estado:** {entry.get('status') or 'pendiente'}\n"
                    f"**Añadido por:** {entry.get('added_by_name') or 'Desconocido'}"
                )
            )
            if anime:
                cover = anime.get("coverImage", {}).get("extraLarge") or anime.get("coverImage", {}).get("large")
                if cover:
                    embed.set_thumbnail(url=cover)
                embed.url = anime.get("siteUrl")
            embeds.append(embed)
        return embeds

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary, row=4)
    async def prev_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.page > 0:
            self.page -= 1
        self.rebuild()
        await interaction.response.edit_message(embeds=self.build_embeds(), view=self)

    @discord.ui.button(label="Página 1/1", style=discord.ButtonStyle.success, row=4)
    async def page_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer()

    @discord.ui.button(label="▶", style=discord.ButtonStyle.primary, row=4)
    async def next_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.page < self.max_page - 1:
            self.page += 1
        self.rebuild()
        await interaction.response.edit_message(embeds=self.build_embeds(), view=self)


class AnimeSelectView(discord.ui.View):
    def __init__(self, results, save_status="pendiente", added_by=None):
        super().__init__(timeout=60)
        self.results = results
        self.save_status = save_status
        self.added_by = added_by

        options = []
        for i, anime in enumerate(results[:25]):
            label = title_of(anime)[:100]
            desc = []
            if anime.get("averageScore") is not None:
                desc.append(f"Score: {anime['averageScore']}")
            if anime.get("episodes") is not None:
                desc.append(f"Episodios: {anime['episodes']}")
            options.append(discord.SelectOption(label=label, description=" | ".join(desc)[:100] if desc else None, value=str(i)))

        self.select = discord.ui.Select(
            placeholder="Elige el anime correcto...",
            min_values=1,
            max_values=1,
            options=options
        )
        self.select.callback = self.select_callback
        self.add_item(self.select)

    async def select_callback(self, interaction: discord.Interaction):
        idx = int(self.select.values[0])
        anime = self.results[idx]
        data = load_list()

        if any(a.get("anilist_id") == anime["id"] for a in data):
            await interaction.response.send_message(f"Ya estaba añadido: **{title_of(anime)}**", ephemeral=True)
            return

        entry = {
            "anilist_id": anime["id"],
            "title": title_of(anime),
            "status": self.save_status,
            "added_by": self.added_by.id if self.added_by else interaction.user.id,
            "added_by_name": self.added_by.display_name if self.added_by else interaction.user.display_name,
            "ratings": []
        }
        data.append(entry)
        save_list(data)

        embed = build_anime_embed(anime, entry=entry)
        await interaction.response.send_message(embed=embed, view=AnimeDetailsView(entry["title"]), ephemeral=True)


async def status_autocomplete(interaction: discord.Interaction, current: str):
    current = current.lower()
    return [app_commands.Choice(name=s, value=s) for s in STATUS_OPTIONS if current in s]


async def saved_series_autocomplete(interaction: discord.Interaction, current: str):
    current = current.lower().strip()
    choices = []
    for display, value in get_saved_series_options():
        if current in display.lower():
            choices.append(app_commands.Choice(name=display, value=value))
        if len(choices) >= 25:
            break
    return choices


def search_and_get_first(title):
    try:
        results = search_anime(title)
        return results[0] if results else None
    except Exception:
        return None


@bot.event
async def on_ready():
    ensure_data_file()
    try:
        synced = await bot.tree.sync()
        print(f"Sincronizados {len(synced)} comandos.")
    except Exception as e:
        print(f"Error al sincronizar comandos: {e}")
    print(f"Conectado como {bot.user}")


serie_group = app_commands.Group(name="serie", description="Gestiona tu lista de animes")
serie_admin_group = app_commands.Group(name="admin", description="Administración")


@serie_group.command(name="guardar", description="Busca un anime y guárdalo")
@app_commands.describe(titulo="Nombre del anime", estado="Estado inicial")
@app_commands.autocomplete(estado=status_autocomplete)
async def serie_guardar(interaction: discord.Interaction, titulo: str, estado: str):
    await interaction.response.defer(ephemeral=True)
    estado = normalize_status(estado)
    if estado not in STATUS_OPTIONS:
        await interaction.followup.send("Estado inválido.", ephemeral=True)
        return
    try:
        results = search_anime(titulo)
    except Exception as e:
        await interaction.followup.send(f"Error buscando anime: {e}", ephemeral=True)
        return
    if not results:
        await interaction.followup.send("No encontré resultados.", ephemeral=True)
        return
    view = AnimeSelectView(results, save_status=estado, added_by=interaction.user)
    embed = discord.Embed(
        title="Resultados encontrados",
        description=f"Selecciona el anime correcto. Se guardará con estado **{estado}**.",
        color=discord.Color.blurple()
    )
    await interaction.followup.send(embed=embed, view=view, ephemeral=True)


@serie_group.command(name="listar", description="Lista tus animes con paginación")
async def serie_listar(interaction: discord.Interaction):
    data = load_list()
    if not data:
        await interaction.response.send_message("Tu lista está vacía.", ephemeral=True)
        return
    view = AnimePageView(data, page=0)
    await interaction.response.send_message(embeds=view.build_embeds(), view=view, ephemeral=True)


@serie_group.command(name="estado", description="Cambia el estado de un anime guardado")
@app_commands.describe(titulo="Título guardado", estado="pendiente, viendo, completado, pausado, abandonado")
@app_commands.autocomplete(titulo=saved_series_autocomplete, estado=status_autocomplete)
async def serie_estado(interaction: discord.Interaction, titulo: str, estado: str):
    estado = normalize_status(estado)
    if estado not in STATUS_OPTIONS:
        await interaction.response.send_message("Estado inválido.", ephemeral=True)
        return
    data = load_list()
    anime = find_saved_anime(data, titulo)
    if not anime:
        await interaction.response.send_message("No encontré ese anime en tu lista.", ephemeral=True)
        return
    anime["status"] = estado
    save_list(data)
    await interaction.response.send_message(f"Estado actualizado: **{anime['title']}** -> **{estado}**", ephemeral=True)


@serie_group.command(name="puntuar", description="Pon nota a un anime")
@app_commands.describe(titulo="Título guardado")
@app_commands.autocomplete(titulo=saved_series_autocomplete)
async def serie_puntuar(interaction: discord.Interaction, titulo: str):
    data = load_list()
    anime = find_saved_anime(data, titulo)
    if not anime:
        await interaction.response.send_message("No encontré esa serie en tu lista.", ephemeral=True)
        return
    await interaction.response.send_modal(RatingModal(anime["title"]))


@serie_group.command(name="random", description="Muestra un anime aleatorio de tu lista")
async def serie_random(interaction: discord.Interaction):
    data = load_list()
    if not data:
        await interaction.response.send_message("Tu lista está vacía.", ephemeral=True)
        return

    entry = random.choice(data)
    anime = search_and_get_first(entry["title"])

    if anime:
        embed = build_anime_embed(anime, entry=entry)
    else:
        embed = discord.Embed(
            title=entry["title"],
            color=discord.Color.gold(),
            description=f"**Estado:** {entry.get('status') or 'pendiente'}"
        )
        embed.add_field(
            name="Añadido por",
            value=entry.get("added_by_name") or "Desconocido",
            inline=True
        )

    await interaction.response.send_message(
        embed=embed,
        view=AnimeDetailsView(entry["title"]),
        ephemeral=True
    )

@serie_admin_group.command(name="borrarlista", description="Borra toda la lista")
@app_commands.checks.has_permissions(administrator=True)
async def serie_admin_borrarlista(interaction: discord.Interaction):
    save_list([])
    await interaction.response.send_message("La lista completa ha sido borrada.", ephemeral=True)


serie_group.add_command(serie_admin_group)
bot.tree.add_command(serie_group)


@bot.tree.command(name="info", description="Muestra la ficha de un anime")
@app_commands.describe(nombre="Nombre del anime")
async def info(interaction: discord.Interaction, nombre: str):
    await interaction.response.defer()
    try:
        results = search_anime(nombre)
    except Exception as e:
        await interaction.followup.send(f"Error buscando anime: {e}")
        return
    if not results:
        await interaction.followup.send("No encontré ese anime.")
        return
    anime = results[0]
    embed = build_anime_embed(anime)
    await interaction.followup.send(embed=embed)


if not TOKEN:
    raise RuntimeError("Falta DISCORD_TOKEN en el archivo .env")

bot.run(TOKEN)
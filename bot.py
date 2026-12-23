import os
import random
import datetime
import threading
from flask import Flask
import discord
from discord.ext import commands
from pymongo import MongoClient

DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN")
MONGO_URI = os.environ.get("MONGO_URI")

mongo_client = MongoClient(
    MONGO_URI,
    serverSelectionTimeoutMS=3000,
    connectTimeoutMS=3000,
    socketTimeoutMS=3000
)
db = mongo_client["nito_bot_db"]
users_col = db["users"]
shop_col = db["shop"]

users_cache = {}
shop_cache = {}

def load_all_cache():
    try:
        for u in users_col.find():
            users_cache[(u["guild_id"], u["user_id"])] = {
                "balance": u.get("balance", 0),
                "inventory": u.get("inventory", []),
                "shop_date": u.get("shop_date", ""),
                "daily_items": u.get("daily_items", [])
            }
        for s in shop_col.find():
            gid = s["guild_id"]
            shop_cache.setdefault(gid, {})[s["item_name"]] = {
                "item_name": s["item_name"],
                "price": s["price"]
            }
        print("DB 메모리 캐시 로드 완료")
    except Exception as e:
        print(f"초기 캐시 로드 경고: {e}")

def save_user_async(guild_id: int, user_id: int):
    data = users_cache.get((guild_id, user_id), {}).copy()
    def task():
        try:
            users_col.update_one(
                {"guild_id": guild_id, "user_id": user_id},
                {"$set": data},
                upsert=True
            )
        except Exception as e:
            print(f"유저 DB 저장 오류: {e}")
    threading.Thread(target=task, daemon=True).start()

def save_shop_async(guild_id: int, item_name: str, price: int = None, delete: bool = False):
    def task():
        try:
            if delete:
                shop_col.delete_one({"guild_id": guild_id, "item_name": item_name})
            else:
                shop_col.update_one(
                    {"guild_id": guild_id, "item_name": item_name},
                    {"$set": {"item_name": item_name, "price": price}},
                    upsert=True
                )
        except Exception as e:
            print(f"상점 DB 저장 오류: {e}")
    threading.Thread(target=task, daemon=True).start()

app = Flask(__name__)

@app.route('/')
def home():
    return "니토 봇 24시간 정상 작동 중"

def run_web():
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)

intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix=";", intents=intents, help_command=None)

def get_kst_date_str() -> str:
    kst = datetime.timezone(datetime.timedelta(hours=9))
    now = datetime.datetime.now(kst)
    if now.hour < 9:
        now -= datetime.timedelta(days=1)
    return now.strftime("%Y-%m-%d")

def get_user_data(guild_id: int, user_id: int) -> dict:
    key = (guild_id, user_id)
    if key not in users_cache:
        users_cache[key] = {"balance": 0, "inventory": [], "shop_date": "", "daily_items": []}
    return users_cache[key]

def get_balance(guild_id: int, user_id: int) -> int:
    return get_user_data(guild_id, user_id)["balance"]

def update_balance(guild_id: int, user_id: int, amount: int):
    data = get_user_data(guild_id, user_id)
    data["balance"] += amount
    save_user_async(guild_id, user_id)

def get_inventory(guild_id: int, user_id: int) -> list:
    return get_user_data(guild_id, user_id)["inventory"]

def get_daily_shop(guild_id: int, user_id: int) -> list:
    today = get_kst_date_str()
    all_items = list(shop_cache.get(guild_id, {}).values())
    if not all_items:
        return []

    user_data = get_user_data(guild_id, user_id)
    if user_data["shop_date"] == today and user_data["daily_items"]:
        saved_names = user_data["daily_items"]
        valid_items = [i for i in all_items if i["item_name"] in saved_names]
        if valid_items:
            return valid_items

    pick_count = min(4, len(all_items))
    picked = random.sample(all_items, pick_count)
    user_data["shop_date"] = today
    user_data["daily_items"] = [i["item_name"] for i in picked]
    save_user_async(guild_id, user_id)
    return picked

class DailyShopButton(discord.ui.Button):
    def __init__(self, owner_id: int, item_name: str, price: int, owned: bool):
        super().__init__(
            label=f"{item_name} ({'보유중' if owned else f'{price:,}P'})",
            style=discord.ButtonStyle.secondary if owned else discord.ButtonStyle.primary,
            disabled=owned
        )
        self.owner_id = owner_id
        self.item_name = item_name

    async def callback(self, interaction: discord.Interaction):
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("❌ 본인 상점만 구매 가능", ephemeral=True)
            return

        guild = interaction.guild
        user = interaction.user
        item = shop_cache.get(guild.id, {}).get(self.item_name)
        if not item:
            await interaction.response.send_message("❌ 상점 내 해당 상품 소멸 상태", ephemeral=True)
            return

        inv = get_inventory(guild.id, user.id)
        if self.item_name in inv:
            await interaction.response.send_message(f"⚠️ [{self.item_name}] 이미 보유 중", ephemeral=True)
            return

        bal = get_balance(guild.id, user.id)
        price = item["price"]
        if bal < price:
            await interaction.response.send_message(f"❌ 잔액 부족 (필요: {price:,}P / 보유: {bal:,}P)", ephemeral=True)
            return

        data = get_user_data(guild.id, user.id)
        data["balance"] -= price
        if self.item_name not in data["inventory"]:
            data["inventory"].append(self.item_name)
        save_user_async(guild.id, user.id)

        await interaction.response.send_message(
            f"🎟️ **{user.display_name}** — **[{self.item_name}]** 구매 완료 (잔액: {data['balance']:,}P)"
        )

class DailyShopView(discord.ui.View):
    def __init__(self, owner_id: int, items: list, inv: list):
        super().__init__(timeout=180)
        for item in items:
            owned = item["item_name"] in inv
            self.add_item(DailyShopButton(owner_id, item["item_name"], item["price"], owned))

@bot.event
async def on_ready():
    print(f'{bot.user} 고속 메모리 캐시 시스템 가동 완료')
@bot.command(name="ban")
@commands.has_permissions(ban_members=True)
async def ban_member(ctx, member: discord.Member):
    await member.ban()
    await ctx.send(f"🔨 **{member.display_name}** 차단 완료")

@bot.command(name="unban")
@commands.has_permissions(ban_members=True)
async def unban_member(ctx, *, user_name: str):
    async for ban_entry in ctx.guild.bans():
        user = ban_entry.user
        if user_name.lower() in user.name.lower() or user_name == str(user.id):
            await ctx.guild.unban(user)
            await ctx.send(f"🔓 **{user.name}** 차단 해제 완료")
            return
    await ctx.send(f"❌ 차단 목록 내 {user_name} 검색 실패")

@bot.command(name="kick")
@commands.has_permissions(kick_members=True)
async def kick_member(ctx, member: discord.Member):
    await member.kick()
    await ctx.send(f"👢 **{member.display_name}** 추방 완료")

@bot.command(name="mute")
@commands.has_permissions(moderate_members=True)
async def mute_member(ctx, member: discord.Member, minutes: int = 10):
    await member.timeout(datetime.timedelta(minutes=minutes))
    await ctx.send(f"🤐 **{member.display_name}** {minutes}분 뮤트 완료")

@bot.command(name="unmute")
@commands.has_permissions(moderate_members=True)
async def unmute_member(ctx, member: discord.Member):
    await member.timeout(None)
    await ctx.send(f"🔊 **{member.display_name}** 뮤트 해제 완료")

@bot.command(name="청소")
@commands.has_permissions(manage_messages=True)
async def clear_messages(ctx, amount: int):
    await ctx.channel.purge(limit=amount + 1)

@bot.command(name="give")
@commands.has_permissions(administrator=True)
async def give_item(ctx, *, args: str):
    parts = args.split()
    if len(parts) < 2:
        await ctx.send("명령어 형식 오류, ;helpAD 참조")
        return

    item_name = parts[0]

    if item_name.lower() in ["m", "돈", "통장", "money"]:
        if len(parts) < 3:
            await ctx.send("지급 수량 누락, ;helpAD 참조")
            return
        member = await commands.MemberConverter().convert(ctx, parts[1])
        try:
            amount = int(parts[2])
        except ValueError:
            await ctx.send("금액 숫자 입력 오류")
            return
        update_balance(ctx.guild.id, member.id, amount)
        new_bal = get_balance(ctx.guild.id, member.id)
        await ctx.send(f"💰 **{member.display_name}** — {amount:,}P 지급 완료 (잔액: {new_bal:,}P)")
        return

    member = await commands.MemberConverter().convert(ctx, parts[-1])
    target_name = " ".join(parts[:-1])

    guild_shop = shop_cache.get(ctx.guild.id, {})
    matched_shop = next((v for k, v in guild_shop.items() if k.lower() == target_name.lower()), None)
    if matched_shop:
        data = get_user_data(ctx.guild.id, member.id)
        if matched_shop["item_name"] not in data["inventory"]:
            data["inventory"].append(matched_shop["item_name"])
            save_user_async(ctx.guild.id, member.id)
        await ctx.send(f"🎟️ **{member.display_name}** — [{matched_shop['item_name']}] 지급 완료")
        return

    role = discord.utils.find(lambda r: r.name.lower() == target_name.lower(), ctx.guild.roles)
    if not role:
        await ctx.send(f"❌ [{target_name}] 상품 또는 역할 검색 실패")
        return
    await member.add_roles(role)
    await ctx.send(f"🎖️ **{member.display_name}** — {role.name} 역할 부여 완료")

@bot.command(name="take")
@commands.has_permissions(administrator=True)
async def take_item(ctx, member: discord.Member, *, target_name: str):
    data = get_user_data(ctx.guild.id, member.id)
    matched_pass = next((i for i in data["inventory"] if i.lower() == target_name.lower()), None)
    if matched_pass:
        data["inventory"].remove(matched_pass)
        save_user_async(ctx.guild.id, member.id)
        await ctx.send(f"🗑️ **{member.display_name}** — [{matched_pass}] 회수 완료")
        return

    role = discord.utils.find(lambda r: r.name.lower() == target_name.lower(), ctx.guild.roles)
    if not role:
        await ctx.send(f"❌ [{target_name}] 상품 또는 역할 검색 실패")
        return
    await member.remove_roles(role)
    await ctx.send(f"🗑️ **{member.display_name}** — {role.name} 역할 회수 완료")

@bot.command(name="lock")
@commands.has_permissions(manage_channels=True)
async def lock_channel(ctx):
    overwrite = ctx.channel.overwrites_for(ctx.guild.default_role)
    overwrite.send_messages = False
    await ctx.channel.set_permissions(ctx.guild.default_role, overwrite=overwrite)
    await ctx.send("🔒 현재 채널 잠금 완료")

@bot.command(name="unlock")
@commands.has_permissions(manage_channels=True)
async def unlock_channel(ctx):
    overwrite = ctx.channel.overwrites_for(ctx.guild.default_role)
    overwrite.send_messages = None
    await ctx.channel.set_permissions(ctx.guild.default_role, overwrite=overwrite)
    await ctx.send("🔓 현재 채널 잠금 해제 완료")
@bot.command(name="상품추가")
@commands.has_permissions(administrator=True)
async def add_shop_item(ctx, *, args: str):
    parts = args.split()
    if len(parts) < 2:
        await ctx.send("명령어 형식 오류, ;helpAD 참조")
        return
    try:
        price = int(parts[-1])
        if price < 0:
            raise ValueError
    except ValueError:
        await ctx.send("가격 숫자 입력 오류")
        return

    item_name = " ".join(parts[:-1])
    guild_shop = shop_cache.setdefault(ctx.guild.id, {})
    existing_key = next((k for k in guild_shop if k.lower() == item_name.lower()), None)
    if existing_key and existing_key != item_name:
        del guild_shop[existing_key]
        save_shop_async(ctx.guild.id, existing_key, delete=True)

    guild_shop[item_name] = {"item_name": item_name, "price": price}
    save_shop_async(ctx.guild.id, item_name, price)
    await ctx.send(f"🏪 상점 로테이션 풀 등록 완료 — **[{item_name}]** ({price:,}P)")

@bot.command(name="상품삭제")
@commands.has_permissions(administrator=True)
async def remove_shop_item(ctx, *, item_name: str):
    guild_shop = shop_cache.get(ctx.guild.id, {})
    matched_key = next((k for k in guild_shop if k.lower() == item_name.lower()), None)
    if matched_key:
        del guild_shop[matched_key]
        save_shop_async(ctx.guild.id, matched_key, delete=True)
        await ctx.send(f"🗑️ 상점 로테이션 풀 삭제 완료 — [{matched_key}]")
    else:
        await ctx.send(f"❌ 상점 내 [{item_name}] 검색 실패")

@bot.command(name="통장", aliases=["잔액"])
async def check_balance(ctx):
    bal = get_balance(ctx.guild.id, ctx.author.id)
    await ctx.send(f"💳 **{ctx.author.display_name}** 통장 잔액: **{bal:,}P**")

@bot.command(name="가방", aliases=["패스"])
async def check_inventory(ctx, member: discord.Member = None):
    target = member or ctx.author
    inv = get_inventory(ctx.guild.id, target.id)
    if not inv:
        await ctx.send(f"🎒 **{target.display_name}** 보유 상품 없음")
        return
    embed = discord.Embed(title=f"🎒 {target.display_name} 보유 목록", color=0x57F287)
    embed.description = "\n".join([f"• **{name}**" for name in inv])
    await ctx.send(embed=embed)

@bot.command(name="shop", aliases=["상점"])
async def view_shop(ctx):
    daily_items = get_daily_shop(ctx.guild.id, ctx.author.id)
    inv = get_inventory(ctx.guild.id, ctx.author.id)
    embed = discord.Embed(title=f"🎯 {ctx.author.display_name} 오늘의 일일 상점", color=0xFF4655)
    embed.add_field(
        name="💎 포인트 충전 가격표",
                value=(
                    value=(
            "• 750P = 1,000원\n"
            "• 1,600P = 2,000원 (+100P)\n"
            "• 2,500P = 3,000원 (+250P)\n"
            "• 4,300P = 5,000원 (+550P)\n"
            "• 9,000P = 10,000원 (+1,500P)"
        ),
        inline=False
    )
    if daily_items:
        lines = []
        for i in daily_items:
            status = " (✅ 보유중)" if i["item_name"] in inv else ""
            lines.append(f"• **{i['item_name']}** — `{i['price']:,}P`{status}")
        embed.add_field(name="🛒 오늘의 랜덤 진열 (4종)", value="\n".join(lines), inline=False)
        embed.set_footer(text="매일 오전 9시(KST) 상품 자동 갱신 | 하단 버튼 클릭 구매")
        view = DailyShopView(ctx.author.id, daily_items, inv)
        await ctx.send(embed=embed, view=view)
    else:
        embed.add_field(name="🛒 오늘의 랜덤 진열", value="등록된 상점 상품 없음", inline=False)
        await ctx.send(embed=embed)

@bot.command(name="송금")
async def transfer_money(ctx, target: discord.Member, amount: int):
    if target.id == ctx.author.id or target.bot:
        await ctx.send("❌ 송금 대상 오류")
        return
    if amount <= 0:
        await ctx.send("송금 금액 숫자 입력 오류")
        return
    bal = get_balance(ctx.guild.id, ctx.author.id)
    if bal < amount:
        await ctx.send(f"❌ 잔액 부족 (보유: {bal:,}P)")
        return
    update_balance(ctx.guild.id, ctx.author.id, -amount)
    update_balance(ctx.guild.id, target.id, amount)
    await ctx.send(f"💸 **{ctx.author.display_name}** ➔ **{target.display_name}** ({amount:,}P 송금 완료)")

@bot.command(name="순위")
async def leaderboard(ctx):
    guild_users = [
        (uid, d["balance"])
        for (gid, uid), d in users_cache.items()
        if gid == ctx.guild.id and d["balance"] > 0
    ]
    if not guild_users:
        await ctx.send("🏆 포인트 보유 유저 없음")
        return
    guild_users.sort(key=lambda x: x[1], reverse=True)
    embed = discord.Embed(title="🏆 서버 부자 순위", color=0xFEE75C)
    lines = []
    for idx, (uid, bal) in enumerate(guild_users[:10], 1):
        member = ctx.guild.get_member(uid)
        name = member.display_name if member else f"알 수 없음({uid})"
        lines.append(f"**{idx}위.** {name} — {bal:,}P")
    embed.description = "\n".join(lines)
    await ctx.send(embed=embed)

@bot.command(name="help")
async def help_command(ctx):
    embed = discord.Embed(title="📋 니토 봇 명령어 목록", color=0xFF4655)
    embed.add_field(
        name="🎯 상점 및 통장",
        value=(
            ";통장 — 보유 잔액 확인\n"
            ";shop — 오늘의 일일 상점 열기 (매일 09:00 갱신)\n"
            ";가방 — 보유 중인 상품 목록 확인\n"
            ";송금 @이름 금액 — 유저 간 포인트 송금\n"
            ";순위 — 포인트 보유 순위 조회\n"
            ";help — 일반 명령어 목록 출력"
        ),
        inline=False
    )
    await ctx.send(embed=embed)

@bot.command(name="helpAD")
@commands.has_permissions(administrator=True)
async def help_admin_command(ctx):
    embed = discord.Embed(title="🛠️ 니토 봇 관리자 명령어 목록", color=0xFEE75C)
    embed.add_field(
        name="🔨 유저 통제",
        value=(
            ";ban @이름 — 서버 영구 차단\n"
            ";unban 이름 — 차단 해제\n"
            ";kick @이름 — 서버 추방\n"
            ";mute @이름 분 — 입력 시간(분) 동안 채팅 금지\n"
            ";unmute @이름 — 채팅 금지 해제\n"
            ";청소 개수 — 메시지 조용히 삭제"
        ),
        inline=False
    )
    embed.add_field(
        name="🎖️ 지급 및 채널 관리",
        value=(
            ";give m @이름 금액 — 포인트 지급\n"
            ";give 상품명 @이름 — 상품 또는 역할 지급\n"
            ";take @이름 상품명 — 상품 또는 역할 회수\n"
            ";lock — 현재 채널 채팅 잠금\n"
            ";unlock — 현재 채널 채팅 잠금 해제"
        ),
        inline=False
    )
    embed.add_field(
        name="🏪 상점 관리",
        value=(
            ";상품추가 상품명 가격 — 일일 상점 풀에 상품 등록\n"
            ";상품삭제 상품명 — 일일 상점 풀에서 상품 제거"
        ),
        inline=False
    )
    await ctx.send(embed=embed)

@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("관리자 권한 필요 🚫")
    elif isinstance(error, commands.MissingRequiredArgument) or isinstance(error, commands.MemberNotFound):
        await ctx.send("명령어 형식 오류 또는 대상 검색 실패, ;help 참조")
    else:
        await ctx.send(f"⚠️ 오류 발생: {error}")

load_all_cache()
threading.Thread(target=run_web).start()
bot.run(DISCORD_TOKEN)

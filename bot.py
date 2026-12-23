import os
import datetime
import threading
from flask import Flask
import discord
from discord.ext import commands
from pymongo import MongoClient

DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN")
MONGO_URI = os.environ.get("MONGO_URI")

mongo_client = MongoClient(MONGO_URI)
db = mongo_client["nito_bot_db"]
users_col = db["users"]
shop_col = db["shop"]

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

def get_balance(guild_id: int, user_id: int) -> int:
    data = users_col.find_one({"guild_id": guild_id, "user_id": user_id})
    return data["balance"] if data else 0

def update_balance(guild_id: int, user_id: int, amount: int):
    users_col.update_one(
        {"guild_id": guild_id, "user_id": user_id},
        {"$inc": {"balance": amount}},
        upsert=True
    )

class ShopButton(discord.ui.Button):
    def __init__(self, role_id: int, role_name: str, price: int):
        super().__init__(
            label=f"{role_name} ({price:,}원)",
            style=discord.ButtonStyle.primary,
            custom_id=f"shop_buy_{role_id}"
        )
        self.role_id = role_id
        self.role_name = role_name
        self.price = price

    async def callback(self, interaction: discord.Interaction):
        guild = interaction.guild
        user = interaction.user
        item = shop_col.find_one({"guild_id": guild.id, "role_id": self.role_id})
        if not item:
            await interaction.response.send_message("❌ 상점 내 해당 상품 소멸 상태", ephemeral=True)
            return

        role = guild.get_role(self.role_id)
        if not role:
            await interaction.response.send_message("❌ 서버 내 해당 역할 소멸 상태", ephemeral=True)
            return

        if role in user.roles:
            await interaction.response.send_message(f"⚠️ {role.name} 역할 이미 보유 중", ephemeral=True)
            return

        bal = get_balance(guild.id, user.id)
        price = item["price"]
        if bal < price:
            await interaction.response.send_message(f"❌ 잔액 부족 (필요: {price:,}원 / 보유: {bal:,}원)", ephemeral=True)
            return

        try:
            await user.add_roles(role)
        except discord.Forbidden:
            await interaction.response.send_message("⚠️ 봇 권한 부족 또는 역할 순서 하위 위치", ephemeral=True)
            return

        update_balance(guild.id, user.id, -price)
        await interaction.response.send_message(f"🛍️ **{role.name}** 구매 완료 (잔액: {bal - price:,}원)", ephemeral=True)

class ShopView(discord.ui.View):
    def __init__(self, items: list):
        super().__init__(timeout=None)
        for item in items[:25]:
            self.add_item(ShopButton(item["role_id"], item["role_name"], item["price"]))

@bot.event
async def on_ready():
    print(f'{bot.user} 버튼 상점 시스템 가동 완료')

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
        await ctx.send(f"💰 **{member.display_name}** — {amount:,}원 지급 완료 (잔액: {new_bal:,}원)")
        return

    member = await commands.MemberConverter().convert(ctx, parts[-1])
    role_name = " ".join(parts[:-1])
    role = discord.utils.find(lambda r: r.name.lower() == role_name.lower(), ctx.guild.roles)
    if not role:
        await ctx.send(f"❌ {role_name} 역할 검색 실패")
        return
    await member.add_roles(role)
    await ctx.send(f"🎖️ **{member.display_name}** — {role.name} 역할 부여 완료")

@bot.command(name="take")
@commands.has_permissions(manage_roles=True)
async def take_role(ctx, member: discord.Member, *, role_name: str):
    role = discord.utils.find(lambda r: r.name.lower() == role_name.lower(), ctx.guild.roles)
    if not role:
        await ctx.send(f"❌ {role_name} 역할 검색 실패")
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
    role_name = " ".join(parts[:-1])
    role = discord.utils.find(lambda r: r.name.lower() == role_name.lower(), ctx.guild.roles)
    if not role:
        await ctx.send(f"❌ {role_name} 역할 검색 실패")
        return
    shop_col.update_one(
        {"guild_id": ctx.guild.id, "role_id": role.id},
        {"$set": {"role_name": role.name, "price": price}},
        upsert=True
    )
    await ctx.send(f"🏪 상점 상품 등록 완료 — {role.name} ({price:,}원)")

@bot.command(name="상품삭제")
@commands.has_permissions(administrator=True)
async def remove_shop_item(ctx, *, role_name: str):
    res = shop_col.delete_one({"guild_id": ctx.guild.id, "role_name": {"$regex": f"^{role_name}$", "$options": "i"}})
    if res.deleted_count > 0:
        await ctx.send(f"🗑️ 상점 상품 삭제 완료 — {role_name}")
    else:
        await ctx.send(f"❌ 상점 내 {role_name} 검색 실패")

@bot.command(name="통장", aliases=["잔액"])
async def check_balance(ctx):
    bal = get_balance(ctx.guild.id, ctx.author.id)
    await ctx.send(f"💳 **{ctx.author.display_name}** 통장 잔액: **{bal:,}원**")

@bot.command(name="shop", aliases=["상점"])
async def view_shop(ctx):
    items = list(shop_col.find({"guild_id": ctx.guild.id}).sort("price", 1))
    if not items:
        await ctx.send("🏪 등록된 상점 상품 없음")
        return
    embed = discord.Embed(title="🏪 서버 역할 상점", color=0x5865F2)
    embed.description = "\n".join([f"• **{i['role_name']}** — {i['price']:,}원" for i in items])
    embed.set_footer(text="하단 버튼 클릭 시 즉시 구매 및 역할 적용")
    view = ShopView(items)
    await ctx.send(embed=embed, view=view)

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
        await ctx.send(f"❌ 잔액 부족 (보유: {bal:,}원)")
        return
    update_balance(ctx.guild.id, ctx.author.id, -amount)
    update_balance(ctx.guild.id, target.id, amount)
    await ctx.send(f"💸 **{ctx.author.display_name}** ➔ **{target.display_name}** ({amount:,}원 송금 완료)")

@bot.command(name="순위")
async def leaderboard(ctx):
    top_users = list(users_col.find({"guild_id": ctx.guild.id, "balance": {"$gt": 0}}).sort("balance", -1).limit(10))
    if not top_users:
        await ctx.send("🏆 돈 보유 유저 없음")
        return
    embed = discord.Embed(title="🏆 서버 부자 순위", color=0xFEE75C)
    lines = []
    for idx, u in enumerate(top_users, 1):
        member = ctx.guild.get_member(u["user_id"])
        name = member.display_name if member else f"알 수 없음({u['user_id']})"
        lines.append(f"**{idx}위.** {name} — {u['balance']:,}원")
    embed.description = "\n".join(lines)
    await ctx.send(embed=embed)

@bot.command(name="help")
async def help_command(ctx):
    embed = discord.Embed(title="📋 니토 봇 명령어 목록", color=0x5865F2)
    embed.add_field(
        name="🏪 상점 및 통장",
        value=(
            ";통장 — 보유 잔액 확인\n"
            ";shop — 역할 상점 열기 (하단 버튼 클릭 구매)\n"
            ";송금 @이름 금액 — 유저 간 돈 송금\n"
            ";순위 — 돈 보유 순위 조회\n"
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
            ";give m @이름 금액 — 돈 지급\n"
            ";give 역할이름 @이름 — 역할 부여\n"
            ";take @이름 역할이름 — 역할 회수\n"
            ";lock — 현재 채널 채팅 잠금\n"
            ";unlock — 현재 채널 채팅 잠금 해제"
        ),
        inline=False
    )
    embed.add_field(
        name="🏪 상점 관리",
        value=(
            ";상품추가 역할이름 가격 — 역할 상품 등록\n"
            ";상품삭제 역할이름 — 역할 상품 제거"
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
    elif isinstance(error, commands.BotMissingPermissions):
        await ctx.send("봇 권한 부족 또는 역할 순서 하위 위치 ⚠️")

threading.Thread(target=run_web).start()
bot.run(DISCORD_TOKEN)

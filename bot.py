import os
import datetime
import threading
from flask import Flask
import discord
from discord.ext import commands
from pymongo import MongoClient

# 1. 환경 변수 불러오기
DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN")
MONGO_URI = os.environ.get("MONGO_URI")

# 2. MongoDB 연결 설정
mongo_client = MongoClient(MONGO_URI)
db = mongo_client["nito_bot_db"]
users_col = db["users"]
shop_col = db["shop"]

# 3. 서버 유지용 가짜 웹페이지 설정
app = Flask(__name__)

@app.route('/')
def home():
    return "니토 봇 24시간 정상 작동 중"

def run_web():
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)

# 4. 디스코드 봇 설정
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

@bot.event
async def on_ready():
    print(f'{bot.user} 상점 및 통제 시스템 가동 완료')

# [기능 1] 기본 관리자 명령어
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
    await ctx.send(f"❌ 차단 목록 내 `{user_name}` 검색 실패")

@bot.command(name="kick")
@commands.has_permissions(kick_members=True)
async def kick_member(ctx, member: discord.Member):
    await member.kick()
    await ctx.send(f"👢 **{member.display_name}** 추방 완료")

@bot.command(name="mute")
@commands.has_permissions(moderate_members=True)
async def mute_member(ctx, *, args: str):
    parts = [p.strip() for p in args.split("-")]
    member_str = parts[0]
    minutes = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 10
    member = await commands.MemberConverter().convert(ctx, member_str)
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

# [기능 2] 역할 및 채널 관리
@bot.command(name="give")
@commands.has_permissions(manage_roles=True)
async def give_role(ctx, *, args: str):
    parts = [p.strip() for p in args.split("-")]
    if len(parts) < 2:
        await ctx.send("명령어 형식 오류, `;help` 참조")
        return
    member = await commands.MemberConverter().convert(ctx, parts[0])
    role_name = parts[1].strip("[]")
    role = discord.utils.find(lambda r: r.name.lower() == role_name.lower(), ctx.guild.roles)
    if not role:
        await ctx.send(f"❌ `{role_name}` 역할 검색 실패")
        return
    await member.add_roles(role)
    await ctx.send(f"🎖️ **{member.display_name}** — `{role.name}` 역할 부여 완료")

@bot.command(name="steal")
@commands.has_permissions(manage_roles=True)
async def steal_role(ctx, *, args: str):
    parts = [p.strip() for p in args.split("-")]
    if len(parts) < 2:
        await ctx.send("명령어 형식 오류, `;help` 참조")
        return
    member = await commands.MemberConverter().convert(ctx, parts[0])
    role_name = parts[1].strip("[]")
    role = discord.utils.find(lambda r: r.name.lower() == role_name.lower(), ctx.guild.roles)
    if not role:
        await ctx.send(f"❌ `{role_name}` 역할 검색 실패")
        return
    await member.remove_roles(role)
    await ctx.send(f"🗑️ **{member.display_name}** — `{role.name}` 역할 회수 완료")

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

# [기능 3] 상점 및 경제 시스템
@bot.command(name="돈지급")
@commands.has_permissions(administrator=True)
async def give_money(ctx, *, args: str):
    parts = [p.strip() for p in args.split("-")]
    if len(parts) < 2:
        await ctx.send("명령어 형식 오류, `;help` 참조")
        return
    member = await commands.MemberConverter().convert(ctx, parts[0])
    try:
        amount = int(parts[1])
    except ValueError:
        await ctx.send("금액 숫자 입력 오류")
        return
    update_balance(ctx.guild.id, member.id, amount)
    new_bal = get_balance(ctx.guild.id, member.id)
    await ctx.send(f"💰 **{member.display_name}** — {amount:,}P 반영 완료 (잔액: {new_bal:,}P)")

@bot.command(name="상품추가")
@commands.has_permissions(administrator=True)
async def add_shop_item(ctx, *, args: str):
    parts = [p.strip() for p in args.split("-")]
    if len(parts) < 2:
        await ctx.send("명령어 형식 오류, `;help` 참조")
        return
    role_name = parts[0].strip("[]")
    try:
        price = int(parts[1])
        if price < 0:
            raise ValueError
    except ValueError:
        await ctx.send("가격 숫자 입력 오류")
        return
    role = discord.utils.find(lambda r: r.name.lower() == role_name.lower(), ctx.guild.roles)
    if not role:
        await ctx.send(f"❌ `{role_name}` 역할 검색 실패")
        return
    shop_col.update_one(
        {"guild_id": ctx.guild.id, "role_id": role.id},
        {"$set": {"role_name": role.name, "price": price}},
        upsert=True
    )
    await ctx.send(f"🏪 상점 상품 등록 완료 — `{role.name}` ({price:,}P)")

@bot.command(name="상품삭제")
@commands.has_permissions(administrator=True)
async def remove_shop_item(ctx, *, role_name: str):
    role_name = role_name.strip("[]")
    res = shop_col.delete_one({"guild_id": ctx.guild.id, "role_name": {"$regex": f"^{role_name}$", "$options": "i"}})
    if res.deleted_count > 0:
        await ctx.send(f"🗑️ 상점 상품 삭제 완료 — `{role_name}`")
    else:
        await ctx.send(f"❌ 상점 내 `{role_name}` 검색 실패")

@bot.command(name="돈", aliases=["잔액"])
async def check_balance(ctx):
    bal = get_balance(ctx.guild.id, ctx.author.id)
    await ctx.send(f"💳 **{ctx.author.display_name}** 보유 잔액: **{bal:,}P**")

@bot.command(name="상점")
async def view_shop(ctx):
    items = list(shop_col.find({"guild_id": ctx.guild.id}).sort("price", 1))
    if not items:
        await ctx.send("🏪 등록된 상점 상품 없음")
        return
    embed = discord.Embed(title="🏪 서버 역할 상점", color=0x5865F2)
    embed.description = "\n".join([f"• **{i['role_name']}** — `{i['price']:,}P`" for i in items])
    embed.set_footer(text="구매 명령어: ;구매 {역할이름}")
    await ctx.send(embed=embed)

@bot.command(name="구매")
async def buy_item(ctx, *, role_name: str):
    role_name = role_name.strip("[]")
    item = shop_col.find_one({"guild_id": ctx.guild.id, "role_name": {"$regex": f"^{role_name}$", "$options": "i"}})
    if not item:
        await ctx.send(f"❌ 상점 내 `{role_name}` 검색 실패")
        return
    role = ctx.guild.get_role(item["role_id"])
    if not role:
        await ctx.send("❌ 서버 내 해당 역할 소멸 상태")
        return
    if role in ctx.author.roles:
        await ctx.send(f"⚠️ `{role.name}` 역할 이미 보유 중")
        return
    bal = get_balance(ctx.guild.id, ctx.author.id)
    price = item["price"]
    if bal < price:
        await ctx.send(f"❌ 잔액 부족 (필요: {price:,}P / 보유: {bal:,}P)")
        return
    await ctx.author.add_roles(role)
    update_balance(ctx.guild.id, ctx.author.id, -price)
    await ctx.send(f"🛍️ **{ctx.author.display_name}** — `{role.name}` 구매 완료 (잔액: {bal - price:,}P)")

@bot.command(name="송금")
async def transfer_money(ctx, *, args: str):
    parts = [p.strip() for p in args.split("-")]
    if len(parts) < 2:
        await ctx.send("명령어 형식 오류, `;help` 참조")
        return
    target = await commands.MemberConverter().convert(ctx, parts[0])
    if target.id == ctx.author.id or target.bot:
        await ctx.send("❌ 송금 대상 오류")
        return
    try:
        amount = int(parts[1])
        if amount <= 0:
            raise ValueError
    except ValueError:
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
    top_users = list(users_col.find({"guild_id": ctx.guild.id, "balance": {"$gt": 0}}).sort("balance", -1).limit(10))
    if not top_users:
        await ctx.send("🏆 포인트 보유 유저 없음")
        return
    embed = discord.Embed(title="🏆 서버 포인트 순위", color=0xFEE75C)
    lines = []
    for idx, u in enumerate(top_users, 1):
        member = ctx.guild.get_member(u["user_id"])
        name = member.display_name if member else f"알 수 없음({u['user_id']})"
        lines.append(f"**{idx}위.** {name} — `{u['balance']:,}P`")
    embed.description = "\n".join(lines)
    await ctx.send(embed=embed)

# [기능 4] 투표 및 도움말
        amount = int(parts[1])
        if amount <= 0:
            raise ValueError
    except ValueError:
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
    top_users = list(users_col.find({"guild_id": ctx.guild.id, "balance": {"$gt": 0}}).sort("balance", -1).limit(10))
    if not top_users:
        await ctx.send("🏆 포인트 보유 유저 없음")
        return
    embed = discord.Embed(title="🏆 서버 포인트 순위", color=0xFEE75C)
    lines = []
    for idx, u in enumerate(top_users, 1):
        member = ctx.guild.get_member(u["user_id"])
        name = member.display_name if member else f"알 수 없음({u['user_id']})"
        lines.append(f"**{idx}위.** {name} — `{u['balance']:,}P`")
    embed.description = "\n".join(lines)
    await ctx.send(embed=embed)

# [기능 4] 투표 및 도움말
코드를 사용할 때는 주의가 필요합니다.
@bot.command(name="투표")
async def poll(ctx, *, args: str):
parts = [p.strip() for p in args.split("-")]
if len(parts) < 3:
await ctx.send("명령어 형식 오류, ;help 참조")
return
title, option1, option2 = parts[0], parts[1], parts[2]
embed = discord.Embed(title=f"📊 {title}", color=0x57F287)
embed.add_field(name="1️⃣ 선택 1", value=option1, inline=False)
embed.add_field(name="2️⃣ 선택 2", value=option2, inline=False)
embed.set_footer(text=f"제안: {ctx.author.display_name}")
msg = await ctx.send(embed=embed)
await msg.add_reaction("1️⃣")
await msg.add_reaction("2️⃣")
@bot.command(name="help")
async def help_command(ctx):
embed = discord.Embed(title="📋 니토 봇 명령어 목록", color=0xFEE75C)
embed.add_field(
name="🛠️ 유저 통제",
value=(
";ban {이름} — 서버 영구 차단\n"
";unban {이름} — 차단 해제\n"
";kick {이름} — 서버 추방\n"
";mute {이름} - {분} — 입력 시간(분) 동안 채팅 금지\n"
";unmute {이름} — 채팅 금지 해제\n"
";청소 {개수} — 메시지 조용히 삭제"
),
inline=False
)
embed.add_field(
name="🎖️ 역할 및 채널 관리",
value=(
";give {이름} - {역할이름} — 역할 부여\n"
";steal {이름} - {역할이름} — 역할 회수\n"
";lock — 현재 채널 채팅 잠금\n"
";unlock — 현재 채널 채팅 잠금 해제"
),
inline=False
)
embed.add_field(
name="🏪 상점 및 포인트",
value=(
";돈지급 {이름} - {금액} — 포인트 지급/차감 (관리자)\n"
";상품추가 {역할이름} - {가격} — 역할 상품 등록 (관리자)\n"
";상품삭제 {역할이름} — 역할 상품 제거 (관리자)\n"
";돈 — 보유 포인트 확인\n"
";상점 — 역할 상점 목록 조회\n"
";구매 {역할이름} — 포인트로 역할 구매\n"
";송금 {이름} - {금액} — 유저 간 포인트 송금\n"
";순위 — 포인트 보유 순위 조회"
),
inline=False
)
embed.add_field(
name="📊 기타 명령어",
value=(
";투표 {제목} - {내용1} - {내용2} — 2지선다 투표\n"
";help — 명령어 목록 출력"
),
inline=False
)
await ctx.send(embed=embed)@bot.event
async def on_command_error(ctx, error):
if isinstance(error, commands.MissingPermissions):
await ctx.send("관리자 권한 필요 🚫")
elif isinstance(error, commands.MissingRequiredArgument) or isinstance(error, commands.MemberNotFound):
await ctx.send("명령어 형식 오류 또는 대상 검색 실패, ;help 참조")
elif isinstance(error, commands.BotMissingPermissions):
await ctx.send("봇 권한 부족 또는 역할 순서 하위 위치 ⚠️")threading.Thread(target=run_web).start()
bot.run(DISCORD_TOKEN)

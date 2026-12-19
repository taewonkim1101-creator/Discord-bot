import os
import datetime
import threading
from flask import Flask
import discord
from discord.ext import commands

# 1. 환경 변수 불러오기
DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN")

# 2. 서버 유지용 가짜 웹페이지 설정
app = Flask(__name__)

@app.route('/')
def home():
    return "니토 봇 24시간 정상 작동 중"

def run_web():
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)

# 3. 디스코드 봇 설정
intents = discord.Intents.default()
intents.message_content = True
intents.members = True
bot = commands.Bot(command_prefix=";", intents=intents, help_command=None)

@bot.event
async def on_ready():
    print(f'{bot.user} 명령어 전용 시스템 가동 완료')

# [기능 1] ;? 도움말 및 명령어 처리
@bot.event
async def on_message(message):
    if message.author == bot.user:
        return

    # ';?' 입력 시 즉시 명령어 목록 출력
    if message.content.strip() == ";?":
        embed = discord.Embed(title="📋 니토 봇 명령어 목록", color=0xFEE75C)
        embed.add_field(
            name="🛠️ 관리 명령어",
            value=(
                "`;ban {이름}` — 서버 영구 차단\n"
                "`;unban {이름}` — 차단 해제\n"
                "`;kick {이름}` — 서버 추방\n"
                "`;mute {이름} - {분}` — 입력한 분만큼 채팅 금지\n"
                "`;unmute {이름}` — 채팅 금지 해제\n"
                "`;청소 {개수}` — 메시지 조용히 삭제"
            ),
            inline=False
        )
        embed.add_field(
            name="📊 기타 명령어",
            value=(
                "`;투표 {제목} - {내용1} - {내용2}` — 2지선다 투표\n"
                "`;?` — 명령어 목록 보기"
            ),
            inline=False
        )
        await message.channel.send(embed=embed)
        return

    await bot.process_commands(message)

# [기능 2] 관리자 명령어 (;ban, ;unban, ;kick, ;mute, ;unmute, ;청소)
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
    await ctx.send(f"❌ 차단 목록에서 `{user_name}` 찾기 실패")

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
    duration = datetime.timedelta(minutes=minutes)
    await member.timeout(duration)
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

# [기능 3] 투표 (;투표)
@bot.command(name="투표")
async def poll(ctx, *, args: str):
    parts = [p.strip() for p in args.split("-")]
    if len(parts) < 3:
        await ctx.send("명령어 형식 오류, `;?` 확인")
        return

    title, option1, option2 = parts[0], parts[1], parts[2]
    embed = discord.Embed(title=f"📊 {title}", color=0x57F287)
    embed.add_field(name="1️⃣ 선택 1", value=option1, inline=False)
    embed.add_field(name="2️⃣ 선택 2", value=option2, inline=False)
    embed.set_footer(text=f"제안자: {ctx.author.display_name}")
    msg = await ctx.send(embed=embed)
    await msg.add_reaction("1️⃣")
    await msg.add_reaction("2️⃣")

# 권한 부족 및 형식 오류 안내
@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("관리자 권한 필요 🚫")
    elif isinstance(error, commands.MissingRequiredArgument) or isinstance(error, commands.MemberNotFound):
        await ctx.send("명령어 형식 오류 또는 대상 찾기 실패, `;?` 확인")

# 실행
threading.Thread(target=run_web).start()
bot.run(DISCORD_TOKEN)

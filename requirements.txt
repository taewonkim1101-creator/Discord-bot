import os
import threading
from flask import Flask
import discord
from discord.ext import commands
from google import genai
from google.genai import types

# 1. Koyeb 환경 변수에서 키 불러오기
DISCORD_TOKEN = os.environ.get("DISCORD_TOKEN")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")

# 2. Koyeb 서버 유지용 가짜 웹페이지 설정
app = Flask(__name__)

@app.route('/')
def home():
    return "관리자 + AI 봇이 24시간 정상 작동 중입니다!"

def run_web():
    port = int(os.environ.get("PORT", 8000))
    app.run(host="0.0.0.0", port=port)

# 3. 제미나이 설정 (반말 친구 컨셉)
client = genai.Client(api_key=GEMINI_API_KEY)
system_instruction = "너는 20대 초반의 유쾌한 한국인 서버 관리자이자 친구야. 무조건 반말을 쓰고, 인터넷 밈이나 드립을 적절히 섞어서 2~3문장 이내로 짧고 센스 있게 대답해."

# 4. 디스코드 봇 설정 (접두사 ';' 사용 및 멤버 감지 권한 추가)
intents = discord.Intents.default()
intents.message_content = True
intents.members = True  # 신규 멤버 입장 감지를 위해 필수!
bot = commands.Bot(command_prefix=";", intents=intents)

@bot.event
async def on_ready():
    print(f'{bot.user} 올인원 관리자 봇 가동 시작!')

# [기능 1] 새로운 멤버가 들어오면 제미나이가 환영 인사
@bot.event
async def on_member_join(member):
    # 서버의 시스템 채널(기본 환영 채널) 찾기
    channel = member.guild.system_channel
    if channel is not None:
        try:
            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=f"우리 디스코드 서버에 '{member.display_name}'님이 새로 들어왔어! 반말로 유쾌하게 환영 인사 한마디 해줘.",
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                )
            )
            await channel.send(f"{member.mention} {response.text}")
        except Exception:
            await channel.send(f"어서 와 {member.mention}! 반가워 ㅋㅋ")

# [기능 2] 일반 대화 (멘션 시 AI 응답 + 명령어 처리)
@bot.event
async def on_message(message):
    if message.author == bot.user:
        return

    # 봇이 멘션(@봇이름)되었을 때 AI 대답
    if bot.user in message.mentions:
        prompt = message.content.replace(f'<@{bot.user.id}>', '').strip()
        if not prompt:
            await message.channel.send("왜 불렀어? 할 말 있으면 해봐 ㅋㅋ")
        else:
            async with message.channel.typing():
                try:
                    response = client.models.generate_content(
                        model="gemini-2.5-flash",
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            system_instruction=system_instruction,
                        )
                    )
                    reply = response.text
                    if len(reply) > 2000:
                        reply = reply[:1990] + "..."
                    await message.channel.send(reply)
                except Exception as e:
                    await message.channel.send(f"앗, 머리가 잠깐 멍해졌어: {e}")

    # 중요: on_message를 쓸 때 ';' 명령어도 정상 작동하게 해주는 코드
    await bot.process_commands(message)

# [기능 3] 관리자 명령어 (;ban, ;kick, ;청소)
@bot.command(name="ban")
@commands.has_permissions(ban_members=True)
async def ban_member(ctx, member: discord.Member, *, reason="사유 없음"):
    await member.ban(reason=reason)
    await ctx.send(f"🔨 **{member.display_name}** 님을 서버에서 영구 차단했어. (사유: {reason})")

@bot.command(name="kick")
@commands.has_permissions(kick_members=True)
async def kick_member(ctx, member: discord.Member, *, reason="사유 없음"):
    await member.kick(reason=reason)
    await ctx.send(f"👢 **{member.display_name}** 님을 서버에서 내보냈어. (사유: {reason})")

@bot.command(name="청소")
@commands.has_permissions(manage_messages=True)
async def clear_messages(ctx, amount: int):
    await ctx.channel.purge(limit=amount + 1)
    msg = await ctx.send(f"🧹 최근 메시지 **{amount}개**를 깔끔하게 지웠어!")
    await msg.delete(delay=3)

# 권한 부족 시 안내
@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("어허, 이 명령어는 서버 관리자만 쓸 수 있어! 🚫")
    elif isinstance(error, commands.MissingRequiredArgument):
        await ctx.send("명령어 형식이 틀렸어! (예: `;ban @유저이름 사유` 또는 `;청소 10`)")

# 실행
threading.Thread(target=run_web).start()
bot.run(DISCORD_TOKEN)

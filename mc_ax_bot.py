"""mc-ax-bot 실행 파일. launchd(local.hermes.mc-ax-bot)가 띄운다. 코드는 app/ 아래에 기능별로 있다.

    .venv/bin/python mc_ax_bot.py
"""
from app import router

if __name__ == "__main__":
    router.main()

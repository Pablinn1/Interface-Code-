@echo off
rem Abre a interface do Coder Studio (sem janela de console)
where pythonw >nul 2>nul && (start "" pythonw "%~dp0interface.py" & exit /b 0)
where pyw >nul 2>nul && (start "" pyw -3 "%~dp0interface.py" & exit /b 0)
echo Nao achei o Python. Instale o Python 3.10 ou mais novo (python.org),
echo marcando "Add python.exe to PATH", e abra este arquivo de novo.
echo Guia completo: INSTALACAO.md, nesta pasta.
pause

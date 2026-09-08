@echo off
REM Inicia o usb-dashboard. Duplo-clique nesse arquivo (ou crie um atalho pra
REM ele na pasta Iniciar do Windows) pra subir o kiosk sem abrir terminal.

cd /d "%~dp0"

if not exist "node_modules" (
    echo [usb-dashboard] node_modules nao encontrado, rodando "npm install" primeiro...
    call npm install
    if errorlevel 1 (
        echo.
        echo [usb-dashboard] npm install falhou. Veja o erro acima.
        pause
        exit /b 1
    )
)

call npm start

if errorlevel 1 (
    echo.
    echo [usb-dashboard] o app fechou com erro. Veja o log acima.
    pause
)

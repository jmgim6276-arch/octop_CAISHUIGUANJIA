TEMPLATE = app
TARGET = tax-advisor-cli
CONFIG += console c++11
CONFIG -= app_bundle
QT += core gui

isEmpty(TAX_SOURCE): error(TAX_SOURCE must refer to the pinned tax advisor checkout)
APP = $$TAX_SOURCE/app
INCLUDEPATH += $$APP $$TAX_SOURCE
include($$APP/taxcalculators.pri)

# Only the calculation engine and its in-memory report dependencies.
SOURCES += $$APP/smarttaxengine.cpp \
    $$APP/monthlypayroll.cpp \
    $$APP/monthlypayrolladapter.cpp \
    $$APP/socialcontribution.cpp \
    $$APP/deductionitems.cpp \
    $$APP/historicalsmarttaxdialogs.cpp \
    $$APP/historicalsmarttaxflows.cpp \
    $$APP/historicalsmarttaxworkers.cpp \
    $$APP/historicalsmarttaxpayroll.cpp \
    $$APP/historicalsmarttaxsupport.cpp \
    $$APP/smarttaxrestoration.cpp \
    $$APP/smarttaxreports.cpp \
    $$APP/historicalequitysource.cpp \
    $$APP/historicalclosuresource.cpp \
    $$APP/historicalhtmlrenderer.cpp \
    $$APP/historicalchartcompiler.cpp \
    $$TAX_SOURCE/cwtjbase.cpp \
    $$TAX_SOURCE/analysishelpers.cpp \
    main.cpp
RESOURCES += $$APP/historical-report-resources.qrc $$APP/smarttaxrestoration.qrc

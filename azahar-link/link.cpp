// Lets the portal connect 3DS players and close Azahar cleanly. Loaded into Azahar with
// LD_PRELOAD by 3ds.sh.
//
// Azahar joins a room only from its own windows and has no clean way to be stopped from
// outside. This presses the buttons a player would, using nothing but Qt and the names in
// Azahar's interface. If those ever change, it reports "failed" and the player can still
// use Azahar's Multiplayer menu.
//
// Files in $EMU_PORTAL_CTL:
//   stop        written by the portal: close Azahar, which writes the game's save data.
//   lan         written by the portal, one line: "off ID", "host ID" or "join ID HOST".
//               A new ID makes a repeated instruction a new one.
//   lan-status  written here: that same line, then a line with the state and the number of
//               players: "off 0", "host 2", "joined 2", "lost 0" or "failed 0".

#include <QAbstractItemModel>
#include <QAction>
#include <QApplication>
#include <QEventLoop>
#include <QFile>
#include <QLineEdit>
#include <QMessageBox>
#include <QPushButton>
#include <QSaveFile>
#include <QTimer>
#include <QTreeView>

#include <arpa/inet.h>
#include <netdb.h>

namespace {

QString dir, done, reported;
bool working = false;
bool joined = false;  // the last instruction got this player into a room

QByteArray read(const QString &name) {
    QFile file(dir + "/" + name);
    return file.open(QIODevice::ReadOnly) ? file.readAll().trimmed() : QByteArray();
}

void report(const QString &state) {
    const QString text = done + "\n" + state + "\n";
    if (text == reported) return;
    QSaveFile file(dir + "/lan-status");
    if (file.open(QIODevice::WriteOnly) && file.write(text.toUtf8()) >= 0 && file.commit()) reported = text;
}

QWidget *window(const char *type) {
    for (QWidget *widget : QApplication::topLevelWidgets())
        if (widget->inherits(type)) return widget;
    return nullptr;
}

QAction *action(const char *name) {
    QWidget *main = window("GMainWindow");
    return main ? main->findChild<QAction *>(name) : nullptr;
}

// Azahar allows leaving a room only while it is in one.
bool connected() {
    QAction *leave = action("action_Leave_Room");
    return leave && leave->isEnabled();
}

QString resolve(const QString &host) {
    addrinfo hints{}, *found = nullptr;
    hints.ai_family = AF_INET;
    if (getaddrinfo(host.toUtf8().constData(), nullptr, &hints, &found) != 0 || !found) return {};
    char text[INET_ADDRSTRLEN] = "";
    inet_ntop(AF_INET, &reinterpret_cast<sockaddr_in *>(found->ai_addr)->sin_addr, text, sizeof text);
    freeaddrinfo(found);
    return text;
}

void wait(int ms) {
    QEventLoop loop;
    QTimer::singleShot(ms, &loop, &QEventLoop::quit);
    loop.exec();
}

// Answers what Azahar asks while an instruction is carried out, and closes the notice it
// shows when the host has left: the portal says that itself.
void answer() {
    auto *box = qobject_cast<QMessageBox *>(QApplication::activeModalWidget());
    if (!box || !(working || (joined && !connected() && box->windowTitle() == "Error"))) return;
    if (auto *yes = box->button(QMessageBox::Yes)) yes->click();
    else if (auto *ok = box->button(QMessageBox::Ok)) ok->click();
    else box->accept();
}

void leave() {
    if (!connected()) return;
    action("action_Leave_Room")->trigger();
    for (int i = 0; i < 20 && connected(); i++) wait(100);
}

bool join(const QString &address) {
    QAction *open = action("action_Connect_To_Room");
    if (address.isEmpty() || !open) return false;
    open->trigger();
    wait(200);
    QWidget *form = window("DirectConnectWindow");
    if (!form) return false;
    auto *ip = form->findChild<QLineEdit *>("ip");
    auto *port = form->findChild<QLineEdit *>("port");
    auto *button = form->findChild<QPushButton *>("connect");
    if (ip && port && button) {
        ip->setText(address);
        port->setText("24872");
        button->click();
        for (int i = 0; i < 80 && !connected(); i++) {
            wait(100);
            if (i > 5 && button->isEnabled() && !connected()) break;  // it has given up
        }
    }
    form->close();
    return connected();
}

// The room's window covers the game and takes the keyboard.
void tidy() {
    wait(200);
    if (QWidget *room = window("ClientRoomWindow")) room->hide();
    wait(200);
    QWidget *main = window("GMainWindow");
    if (main && !QApplication::activeModalWidget()) {
        main->raise();
        main->activateWindow();
    }
}

int players() {
    QWidget *room = window("ClientRoomWindow");
    auto *list = room ? room->findChild<QTreeView *>("player_view") : nullptr;
    return list && list->model() ? list->model()->rowCount() : 1;
}

QString state(const QString &kind) {
    if (connected()) return QString("%1 %2").arg(kind == "join" ? "joined" : "host").arg(players());
    if (kind == "off") return "off 0";
    return joined ? "lost 0" : "failed 0";
}

void tick() {
    if (working) return;
    if (QFile::exists(dir + "/stop")) {
        // Azahar may still be starting, or a dialog may be open: this is tried again.
        if (QAction *exit = action("action_Exit")) exit->trigger();
        return;
    }
    const QString wanted = QString::fromUtf8(read("lan"));
    if (wanted.isEmpty()) return;
    const QStringList words = wanted.split(' ');
    if (wanted != done) {
        // A player who is using a dialog is not interrupted.
        if (!window("GMainWindow") || QApplication::activeModalWidget()) return;
        working = true;
        joined = false;
        leave();
        if (words[0] == "host") joined = join("127.0.0.1");
        if (words[0] == "join" && words.size() > 2) joined = join(resolve(words[2]));
        tidy();
        done = wanted;
        working = false;
    }
    report(state(words[0]));
}

void start() {
    dir = qEnvironmentVariable("EMU_PORTAL_CTL", "/config/.emu-portal");
    // Programs that Azahar starts must not load this too.
    QByteArrayList preload = qgetenv("LD_PRELOAD").split(':');
    preload.removeIf([](const QByteArray &name) { return name.endsWith("azahar-link.so"); });
    qputenv("LD_PRELOAD", preload.join(':'));
    QTimer::singleShot(0, qApp, [] {
        auto *answers = new QTimer(qApp);
        QObject::connect(answers, &QTimer::timeout, answer);
        answers->start(50);
        auto *ticks = new QTimer(qApp);
        QObject::connect(ticks, &QTimer::timeout, tick);
        ticks->start(500);
    });
}

}  // namespace

Q_COREAPP_STARTUP_FUNCTION(start)

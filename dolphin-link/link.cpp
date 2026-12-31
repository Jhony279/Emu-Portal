// Connects friends' Wii Remotes as they join and disconnects them as they leave. Loaded into
// Dolphin with LD_PRELOAD by wii.sh.
//
// Dolphin reads the kind of each Wii Remote only as it starts, but its settings window can change
// it while a game runs. This opens that window without showing it and makes the choice there,
// using nothing but Qt. If the window ever changes, wii.sh still connects the Wii Remotes of the
// friends who are there when the console is reset.
//
// Files in $EMU_PORTAL_CTL:
//   controllers         written by the portal: a number for each of the ports 2, 3 and 4, where 0 is
//                       nothing, and then one that resets the console when it changes (see wii.sh).
//   controllers-status  written here: the first three numbers once they are in effect.

#include <QAction>
#include <QApplication>
#include <QComboBox>
#include <QEvent>
#include <QFile>
#include <QMainWindow>
#include <QSaveFile>
#include <QTimer>

namespace {

QString dir, reported;
int attempts = 0;

QString read(const QString &name) {
    QFile file(dir + "/" + name);
    return file.open(QIODevice::ReadOnly) ? QString::fromUtf8(file.readAll()).simplified() : QString();
}

// The lists that offer None, Emulated Wii Remote and Real Wii Remote, one per Wii Remote.
QList<QComboBox *> remotes() {
    QList<QComboBox *> found;
    for (QWidget *top : QApplication::topLevelWidgets())
        for (QComboBox *box : top->findChildren<QComboBox *>())
            if (box->count() == 3 && box->itemText(1) == "Emulated Wii Remote" && !found.contains(box)) found << box;
    return found;
}

// Keeps a window from appearing over the game.
class Unseen : public QObject {
protected:
    bool eventFilter(QObject *object, QEvent *event) override {
        if (event->type() == QEvent::Polish && object->isWidgetType()) {
            auto *widget = static_cast<QWidget *>(object);
            if (widget->isWindow()) widget->setAttribute(Qt::WA_DontShowOnScreen);
        }
        return false;
    }
};

void openSettings() {
    for (QWidget *top : QApplication::topLevelWidgets()) {
        if (!qobject_cast<QMainWindow *>(top)) continue;
        for (QAction *action : top->findChildren<QAction *>()) {
            if (action->text().remove('&') != "Controller Settings") continue;
            Unseen unseen;
            const QWidgetList before = QApplication::topLevelWidgets();
            qApp->installEventFilter(&unseen);
            action->trigger();
            qApp->removeEventFilter(&unseen);
            for (QWidget *window : QApplication::topLevelWidgets())
                if (!before.contains(window) && window->testAttribute(Qt::WA_DontShowOnScreen)) window->hide();
            return;
        }
    }
}

void tick() {
    const QStringList wanted = read("controllers").split(' ').mid(0, 3);
    if (wanted.size() != 3) return;
    const QString line = wanted.join(' ');
    if (line == reported) return;
    QList<QComboBox *> boxes = remotes();
    if (boxes.size() < 4) {
        // Dolphin may still be starting. After that, there is no point in trying for ever.
        if (attempts++ < 60) openSettings();
        return;
    }
    for (int i = 0; i < 3; i++) boxes[i + 1]->setCurrentIndex(wanted[i] == "0" ? 0 : 1);
    QSaveFile file(dir + "/controllers-status");
    if (file.open(QIODevice::WriteOnly) && file.write(line.toUtf8()) >= 0 && file.commit()) reported = line;
}

void start() {
    dir = qEnvironmentVariable("EMU_PORTAL_CTL", "/config/.emu-portal");
    // Programs that Dolphin starts must not load this too.
    QByteArrayList preload = qgetenv("LD_PRELOAD").split(':');
    preload.removeIf([](const QByteArray &name) { return name.endsWith("dolphin-link.so"); });
    qputenv("LD_PRELOAD", preload.join(':'));
    QTimer::singleShot(0, qApp, [] {
        auto *ticks = new QTimer(qApp);
        QObject::connect(ticks, &QTimer::timeout, tick);
        ticks->start(500);
    });
}

}  // namespace

Q_COREAPP_STARTUP_FUNCTION(start)
